"""Fetch -> prefilter -> classify -> store -> render.

Run it with:  python -m src.pipeline
"""

from __future__ import annotations

import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import yaml

from . import store
from .classify import classify, load_taxonomy, prefilter
from .models import Posting
from .sources import AGGREGATORS, REGISTRY, SourceError
from .sources import smartrecruiters as sr
from .sources import workday as wd

CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config")


def load_companies(path: str | None = None) -> dict:
    path = path or os.path.join(CONFIG_DIR, "companies.yaml")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def fetch_company(company: dict) -> tuple[dict, list[Posting], str | None]:
    fn = REGISTRY.get(company["source"])
    if fn is None:
        return company, [], f"unknown source {company['source']}"
    try:
        return company, fn(company), None
    except SourceError as exc:
        return company, [], str(exc)
    except Exception as exc:  # noqa: BLE001
        return company, [], f"{type(exc).__name__}: {exc}"


def run(
    config_path: str | None = None,
    db_path: str = store.DEFAULT_DB,
    workers: int = 8,
    use_claude: bool = True,
) -> dict:
    started = datetime.now(timezone.utc).isoformat()
    cfg = load_companies(config_path)
    tax = load_taxonomy()
    settings = cfg.get("settings", {})
    enabled = set(settings.get("families", [f["name"] for f in tax.families]))

    companies = [c for c in cfg["companies"] if c.get("enabled", True)]
    print(f"scanning {len(companies)} companies with {workers} workers\n")

    scanned = 0
    kept: list[Posting] = []
    ambiguous: list[Posting] = []
    ok_slugs: list[str] = []
    failures: list[tuple[str, str]] = []
    health: list[dict] = []

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(fetch_company, c) for c in companies]
        for fut in as_completed(futures):
            company, postings, err = fut.result()
            if err:
                failures.append((company["name"], err))
                health.append(
                    {"name": company["name"], "slug": company["slug"],
                     "state": "failed", "scanned": 0, "kept": 0, "error": err[:200]}
                )
                print(f"  !! {company['name']:<28} {err}")
                continue
            ok_slugs.append(company["slug"])
            scanned += len(postings)
            for p in postings:
                p.feed = company["slug"]

            candidates = [p for p in postings if prefilter(p, tax, enabled)]

            # SmartRecruiters needs a second call per posting for the body;
            # only pay for it on postings that survived the title filter.
            if company["source"] == "smartrecruiters":
                for p in candidates:
                    sr.hydrate(company, p)

            # Workday hides multi-site postings behind "5 Locations" and gives
            # no description at all. Resolve those - by default only the ones
            # whose location is a bare count, which is where roles in your
            # metros go missing. Set resolve_details: true on a company (or
            # settings.resolve_details) to resolve every candidate instead.
            if company["source"] == "workday":
                resolve_all = company.get(
                    "resolve_details", settings.get("resolve_details", False)
                )
                targets = [
                    p for p in candidates
                    if resolve_all or p.location.startswith("Multiple locations")
                ]
                for p in targets:
                    wd.resolve(company, p)
                if targets:
                    print(
                        f"     resolved {len(targets)} posting(s) for "
                        f"{company['name']}"
                    )

            for p in candidates:
                classify(p, tax, enabled)
            in_scope = [p for p in candidates if p.in_scope]
            kept.extend(in_scope)
            # Kept, but the posting never said what experience level it wants.
            # These render in the "maybe" section, and are what the optional
            # Claude pass looks at.
            ambiguous.extend(p for p in in_scope if p.confidence == "borderline")
            health.append(
                {
                    "name": company["name"],
                    "slug": company["slug"],
                    # "empty" means the board answered but listed no jobs at
                    # all - usually a sign the token or site slug is stale.
                    "state": "ok" if postings else "empty",
                    "scanned": len(postings),
                    "kept": len(in_scope),
                    "error": "",
                }
            )
            orgs = ""
            if company["source"] in AGGREGATORS:
                orgs = f"  across {len({p.company for p in in_scope})} orgs"
            print(
                f"  ok {company['name']:<28} {len(postings):>5} scanned  "
                f"{len(candidates):>3} candidates  {len(in_scope):>3} kept{orgs}"
            )

    # Ambiguous tail -> Claude, if a key is configured.
    if use_claude and ambiguous:
        from .classify import claude_pass

        n = claude_pass(ambiguous, tax)
        if n:
            # claude_pass mutates in place; drop the ones it ruled out.
            kept = [p for p in kept if p.in_scope]
            print(
                f"\nclaude reviewed {len(ambiguous)} borderline postings, "
                f"{sum(1 for p in ambiguous if p.in_scope)} survived"
            )

    conn = store.connect(db_path)
    new, updated = store.upsert(conn, kept)
    closed = store.close_missing(conn, ok_slugs, started)
    purged = store.purge_closed(conn, settings.get("purge_closed_after_days", 45))
    store.record_run(
        conn,
        started_at=started,
        scanned=scanned,
        kept=len(kept),
        companies_ok=len(ok_slugs),
        companies_failed=len(failures),
        notes="; ".join(f"{n}: {e}" for n, e in failures)[:2000],
        health=sorted(health, key=lambda h: (h["state"] == "ok", h["name"])),
    )

    summary = {
        "scanned": scanned,
        "kept": len(kept),
        "new": new,
        "updated": updated,
        "closed": closed,
        "purged": purged,
        "companies_ok": len(ok_slugs),
        "failures": failures,
    }
    print(
        f"\n{scanned:,} postings scanned -> {len(kept):,} in scope "
        f"({new} new, {closed} newly closed, {purged} purged)"
    )
    if failures:
        print(f"{len(failures)} companies failed; run scripts/validate_boards.py")
    conn.close()
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Refresh the openings board.")
    ap.add_argument("--config", default=None)
    ap.add_argument("--db", default=store.DEFAULT_DB)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--no-claude", action="store_true")
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args()

    run(args.config, args.db, args.workers, use_claude=not args.no_claude)

    if not args.no_render:
        from .render_site import render

        out = render(db_path=args.db)
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
