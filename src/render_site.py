"""Render the static board from the database."""

from __future__ import annotations

import json
import os
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone

import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import store

ROOT = os.path.dirname(os.path.dirname(__file__))
TEMPLATES = os.path.join(ROOT, "templates")
PUBLIC = os.path.join(ROOT, "public")

INDUSTRY_LABELS = {
    "sports": "Sports",
    "entertainment": "Entertainment",
    "retail": "Retail & Commerce",
    "consulting": "Consulting",
    "ai": "AI",
    "corporate": "Texas HQ",
    "energy": "Energy & Industrial",
}


_PUNCT = re.compile(r"[^a-z0-9]+")
# Sources that carry a company's own postings; preferred over an aggregator
# when the same job shows up in both places, so the link goes direct.
DIRECT_SOURCES = {"greenhouse", "lever", "ashby", "smartrecruiters", "workday"}
SOURCE_LABELS = {
    "teamworkonline": "TeamWork Online",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
    "smartrecruiters": "SmartRecruiters",
    "workday": "Workday",
    "demo": "sample data",
}


def _norm_title(title: str) -> str:
    return _PUNCT.sub(" ", (title or "").lower()).strip()


def merge_duplicates(rows: list[dict]) -> list[dict]:
    """Collapse the same job appearing on more than one board.

    Matched on company + normalized title. The surviving row keeps the
    earliest first_seen (so "new this week" stays honest), prefers a direct
    company board for the apply link, and records every source it was seen on.
    """
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["company_slug"], _norm_title(r["title"]))].append(r)

    merged: list[dict] = []
    for dupes in groups.values():
        if len(dupes) == 1:
            r = dict(dupes[0])
            r["also_on"] = []
            merged.append(r)
            continue
        # Prefer an open posting on a direct board; fall back to first.
        best = sorted(
            dupes,
            key=lambda r: (
                r["status"] != "open",
                r["source"] not in DIRECT_SOURCES,
                r["first_seen"],
            ),
        )[0]
        row = dict(best)
        row["first_seen"] = min(r["first_seen"] for r in dupes)
        row["deadline"] = next((r["deadline"] for r in dupes if r.get("deadline")), "")
        row["also_on"] = sorted(
            {
                SOURCE_LABELS.get(r["source"], r["source"])
                for r in dupes
                if r["source"] != best["source"]
            }
        )
        merged.append(row)
    return merged


def build_payload(db_path: str = store.DEFAULT_DB) -> dict:
    conn = store.connect(db_path)
    rows = merge_duplicates(store.in_scope_rows(conn))
    run = store.last_run(conn)
    conn.close()

    with open(os.path.join(ROOT, "config", "companies.yaml"), encoding="utf-8") as fh:
        settings = yaml.safe_load(fh).get("settings", {})

    for r in rows:
        r["industry_label"] = INDUSTRY_LABELS.get(r["industry"], r["industry"].title())
        r["is_new"] = _days_since(r["first_seen"]) <= 7
        r["days_open"] = _days_since(r["first_seen"])
        r["tier"] = r.get("location_tier") or "outside"
        r["timing"] = r.get("start_timing") or "now"
        r["confidence"] = r.get("confidence") or "confident"
        r["closes_in"] = _days_until(r.get("deadline"))
        r["deadline_label"] = _deadline_label(r.get("deadline"))

    open_rows = [r for r in rows if r["status"] == "open"]
    target_rows = [
        r for r in open_rows
        if r["tier"] == "target" and r["confidence"] == "confident"
    ]
    by_industry = Counter(r["industry_label"] for r in target_rows)
    by_family = Counter(r["role_family"] for r in target_rows)
    by_tier = Counter(r["tier"] for r in open_rows)

    return {
        "postings": rows,
        "generated_at": datetime.now(timezone.utc).strftime("%b %-d, %Y at %H:%M UTC"),
        "title": settings.get("site_title", "Openings"),
        "subtitle": settings.get("site_subtitle", ""),
        "stats": {
            "open": len(open_rows),
            "target": len(target_rows),
            "other_texas": by_tier.get("other_texas", 0),
            "outside": by_tier.get("outside", 0),
            "next_cycle": sum(1 for r in target_rows if r["timing"] == "next_cycle"),
            "maybe": sum(
                1 for r in open_rows
                if r["tier"] == "target" and r["confidence"] == "borderline"
            ),
            "closing_soon": sum(
                1 for r in target_rows
                if r["closes_in"] is not None and 0 <= r["closes_in"] <= 14
            ),
            "closed": len(rows) - len(open_rows),
            "companies": len({r["company"] for r in target_rows}),
            "scanned": (run or {}).get("scanned", 0),
            "by_industry": sorted(by_industry.items(), key=lambda kv: -kv[1]),
            "by_family": sorted(by_family.items(), key=lambda kv: -kv[1]),
        },
        "facets": {
            "industries": sorted({r["industry_label"] for r in rows}),
            "families": sorted({r["role_family"] for r in rows}),
            "companies": sorted({r["company"] for r in rows}),
            "locations": sorted(
                {r["location_bucket"] for r in rows if r["tier"] == "target"}
            ),
        },
        "health": _health(run),
    }


def _health(run: dict | None) -> dict:
    """Per-source outcome of the last run, for the footer health line."""
    if not run:
        return {"ok": 0, "problems": [], "checked": 0}
    try:
        entries = json.loads(run.get("health") or "[]")
    except (ValueError, TypeError):
        entries = []
    problems = [e for e in entries if e.get("state") != "ok"]
    return {
        "checked": len(entries),
        "ok": len(entries) - len(problems),
        "problems": [
            {
                "name": e.get("name", "?"),
                "state": e.get("state", "failed"),
                "error": (e.get("error") or "")[:160],
            }
            for e in problems
        ],
    }


def _days_until(iso: str | None) -> int | None:
    """Days from today until an ISO deadline; negative once it has passed."""
    if not iso:
        return None
    try:
        return (date.fromisoformat(iso) - date.today()).days
    except ValueError:
        return None


def _deadline_label(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        return date.fromisoformat(iso).strftime("%b %-d")
    except ValueError:
        return ""


def _days_since(iso: str) -> int:
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return 999
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then).days


def render(db_path: str = store.DEFAULT_DB, out_dir: str = PUBLIC) -> str:
    payload = build_payload(db_path)
    env = Environment(
        loader=FileSystemLoader(TEMPLATES),
        autoescape=select_autoescape(["html"]),
    )
    html = env.get_template("index.html").render(
        data_json=json.dumps(payload["postings"], separators=(",", ":")),
        **payload,
    )
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "index.html")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html)
    with open(os.path.join(out_dir, "data.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=1)
    return path


if __name__ == "__main__":
    print(render())
