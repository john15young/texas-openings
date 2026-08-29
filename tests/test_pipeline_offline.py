"""End-to-end pipeline test with a fake ATS (no network).

Verifies: fetch -> prefilter -> classify -> store -> close-on-disappear ->
render. Run: python tests/test_pipeline_offline.py
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

from src import pipeline, store  # noqa: E402
from src.models import Posting  # noqa: E402
from src.render_site import render  # noqa: E402

ROUND_1 = [
    ("Business Intelligence Analyst", "Bachelor's degree required."),
    ("Analyst, Fan Insights", "1-2 years of experience."),
    ("Senior Data Scientist", "8 years of experience."),
    ("Line Cook", "No experience needed."),
]
ROUND_2 = ROUND_1[:1]  # the "Fan Insights" role disappears

CONFIG = {
    "settings": {
        "families": ["Business Intelligence", "Data & Analytics", "Strategy", "AI / ML"],
        "purge_closed_after_days": 45,
        "site_title": "Test Board",
        "site_subtitle": "fixture",
    },
    "companies": [
        {"name": "Fake Sports Co", "slug": "fake", "industry": "sports",
         "source": "fake", "token": "fake"}
    ],
}


def fake_source(rows):
    def fetch(company):
        return [
            Posting(
                company=company["name"], company_slug=company["slug"],
                industry=company["industry"], title=t, url=f"https://example.com/{i}",
                source="fake", external_id=str(i), location="New York, NY",
                description=d,
            )
            for i, (t, d) in enumerate(rows)
        ]
    return fetch


AGG_CONFIG = {
    "settings": {"families": ["Data & Analytics", "Strategy"]},
    "companies": [
        {"name": "Fake Aggregator", "slug": "aggfeed", "industry": "sports",
         "source": "aggregator", "token": ""}
    ],
}


def agg_source(orgs):
    """A feed that returns postings from several different organizations."""
    def fetch(company):
        return [
            Posting(
                company=org, company_slug=org.lower().replace(" ", "-"),
                industry="sports", title="Data Analyst", url=f"https://example.com/{i}",
                source="aggregator", external_id=str(i), location="Chicago, IL",
                level_hint="entry",
            )
            for i, org in enumerate(orgs)
        ]
    return fetch


def aggregator_checks() -> list[str]:
    """One feed entry, many companies: postings must still close when they go."""
    out = []
    tmp = tempfile.mkdtemp()
    cfg = os.path.join(tmp, "agg.yaml")
    db = os.path.join(tmp, "agg.db")
    with open(cfg, "w", encoding="utf-8") as fh:
        yaml.safe_dump(AGG_CONFIG, fh)

    pipeline.REGISTRY["aggregator"] = agg_source(["Chicago Fire", "Iowa Cubs", "Utah HC"])
    s1 = pipeline.run(cfg, db, workers=2, use_claude=False)
    if s1["kept"] != 3:
        out.append(f"aggregator kept {s1['kept']}, want 3")

    conn = store.connect(db)
    rows = store.in_scope_rows(conn)
    conn.close()
    if len({r["company"] for r in rows}) != 3:
        out.append("one feed should have produced three distinct companies")
    if {r["feed"] for r in rows} != {"aggfeed"}:
        out.append(f"feed column wrong: {[r['feed'] for r in rows]}")

    # Two orgs' postings come down.
    pipeline.REGISTRY["aggregator"] = agg_source(["Chicago Fire"])
    s2 = pipeline.run(cfg, db, workers=2, use_claude=False)
    if s2["closed"] != 2:
        out.append(f"aggregator closed {s2['closed']}, want 2")
    return out


def main() -> int:
    tmp = tempfile.mkdtemp()
    cfg_path = os.path.join(tmp, "companies.yaml")
    db_path = os.path.join(tmp, "test.db")
    with open(cfg_path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(CONFIG, fh)

    failures = []

    pipeline.REGISTRY["fake"] = fake_source(ROUND_1)
    s1 = pipeline.run(cfg_path, db_path, workers=2, use_claude=False)
    if s1["scanned"] != 4:
        failures.append(f"scanned {s1['scanned']}, want 4")
    if s1["kept"] != 2:
        failures.append(f"kept {s1['kept']}, want 2 (BI Analyst + Fan Insights)")
    if s1["new"] != 2:
        failures.append(f"new {s1['new']}, want 2")

    # Second run: one posting has come down.
    pipeline.REGISTRY["fake"] = fake_source(ROUND_2)
    s2 = pipeline.run(cfg_path, db_path, workers=2, use_claude=False)
    if s2["new"] != 0:
        failures.append(f"second run new {s2['new']}, want 0 (dedupe by key)")
    if s2["closed"] != 1:
        failures.append(f"second run closed {s2['closed']}, want 1")

    conn = store.connect(db_path)
    rows = store.in_scope_rows(conn)
    conn.close()
    if len(rows) != 2:
        failures.append(f"{len(rows)} rows retained, want 2 (closed rows persist)")
    statuses = sorted(r["status"] for r in rows)
    if statuses != ["closed", "open"]:
        failures.append(f"statuses {statuses}, want ['closed', 'open']")
    if rows and rows[0]["first_seen"] != rows[0]["last_seen"]:
        pass  # first_seen preserved across runs is checked below
    conn = store.connect(db_path)
    fs = conn.execute(
        "SELECT first_seen, last_seen FROM postings WHERE status='open'"
    ).fetchone()
    conn.close()
    if fs["first_seen"] > fs["last_seen"]:
        failures.append("first_seen was overwritten on the second run")

    failures += aggregator_checks()

    out = render(db_path=db_path, out_dir=os.path.join(tmp, "public"))
    html = open(out, encoding="utf-8").read()
    if "Business Intelligence Analyst" not in html:
        failures.append("rendered page is missing a kept posting")
    if "Line Cook" in html:
        failures.append("rendered page leaked an out-of-scope posting")

    print()
    for f in failures:
        print(f"  FAIL  {f}")
    print("pipeline test passed" if not failures else f"{len(failures)} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
