#!/usr/bin/env python3
"""Seed the database with sample postings so you can preview the site
before any real board is scraped.

    python scripts/demo_seed.py && python -m src.render_site && open public/index.html

The rows are fictional placeholders with example.com links, not real openings.
Delete data/openings.db before your first real refresh.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import store  # noqa: E402
from src.classify import classify, load_taxonomy  # noqa: E402
from src.models import Posting  # noqa: E402

SAMPLES = [
    # (company, slug, industry, title, location, description)
    # Target metros
    ("AT&T", "att", "corporate", "Business Intelligence Analyst", "Dallas, TX", "1-2 years of experience."),
    ("Toyota North America", "toyota", "corporate", "Analyst, Supply Chain Analytics", "Plano, TX", "Bachelor's degree required."),
    ("Dell Technologies", "dell", "corporate", "Data Analyst, Sales Strategy", "Round Rock, TX", "0-2 years."),
    ("Sysco", "sysco", "corporate", "Analyst, Pricing Analytics", "Houston, TX", "Recent grad welcome."),
    ("Chevron", "chevron", "energy", "Data Scientist - University Program", "Houston, TX", "For candidates graduating in May 2027. Apply by 9/5/2026."),
    ("ConocoPhillips", "conocophillips", "energy", "Business Analyst, Commercial", "Houston, TX", "1-3 years."),
    ("Vistra", "vistra", "energy", "Analyst, Market Strategy", "Irving, TX", "Entry-level."),
    ("Dallas Stars", "dallas-stars", "sports", "Coordinator, Business Intelligence", "Dallas, TX", ""),
    ("Houston Astros", "houston-astros", "sports", "Analyst, Baseball Research", "Houston, TX", ""),
    ("FC Dallas", "fc-dallas", "sports", "Data & Analytics Coordinator", "Frisco, TX", ""),
    ("Electronic Arts", "ea", "entertainment", "Data Analyst, Player Insights", "Austin, TX", "0-2 years."),
    ("Deloitte", "deloitte", "consulting", "Business Analyst - 2027 Start", "Dallas, TX", "Summer 2027 start date. Applications close on October 15, 2026."),
    ("Accenture", "accenture", "consulting", "Consulting Analyst, Data & AI", "Austin, TX", "University recruiting program."),
    ("USAA", "usaa", "corporate", "Decision Science Analyst I", "San Antonio, TX", "Bachelor's degree required."),
    ("Whataburger", "whataburger", "corporate", "Analyst, Category Insights", "San Antonio, TX", "1-2 years."),
    ("Texas Tech Athletics", "texas-tech", "sports", "Analytics Coordinator", "Lubbock, TX", ""),
    # Out of area - these render in the collapsed section
    ("Anthropic", "anthropic", "ai", "Business Intelligence Analyst", "San Francisco, CA", "1-3 years."),
    ("Spotify", "spotify", "entertainment", "Associate, Audience Analytics", "New York, NY", "0-2 years."),
    ("Instacart", "instacart", "retail", "Data Analyst I", "Remote - US", "New graduates encouraged."),
    # Borderline: right role and metro, but no experience signal at all.
    ("Sysco", "sysco", "corporate", "Business Intelligence Developer", "Houston, TX", "Join our data team."),
    ("AT&T", "att", "corporate", "Data Scientist, Network Insights", "Dallas, TX", "Support reporting for the network org."),
    # Duplicate: the same Astros job seen on both TeamWork Online and elsewhere.
    ("Houston Astros", "houston-astros", "sports", "Analyst - Baseball Research", "Houston, TX", "", "teamworkonline"),
]


def main() -> int:
    tax = load_taxonomy()
    postings = []
    for i, row in enumerate(SAMPLES):
        name, slug, industry, title, loc, desc = row[:6]
        source = row[6] if len(row) > 6 else "demo"
        p = Posting(
            company=name, company_slug=slug, industry=industry, title=title,
            url=f"https://example.com/demo/{slug}/{i}", source=source,
            external_id=f"demo-{i}", location=loc, description=desc,
            feed=slug,
            # The two team listings stand in for TeamWork Online rows, which
            # arrive with the board's own experience label instead of a body.
            level_hint="entry" if not desc else "",
        )
        classify(p, tax)
        postings.append(p)

    kept = [p for p in postings if p.in_scope]
    conn = store.connect()
    new, updated = store.upsert(conn, kept)
    store.record_run(
        conn, started_at="", scanned=len(SAMPLES), kept=len(kept),
        companies_ok=len({p.company_slug for p in kept}), notes="demo seed",
        # A sample health payload so the footer line is visible in the preview.
        health=[
            {"name": "Nike", "slug": "nike", "state": "failed", "scanned": 0,
             "kept": 0, "error": "404 from boards-api.greenhouse.io"},
            {"name": "Etsy", "slug": "etsy", "state": "empty", "scanned": 0,
             "kept": 0, "error": ""},
        ] + [
            {"name": n, "slug": n.lower(), "state": "ok", "scanned": 10,
             "kept": 1, "error": ""}
            for n in sorted({p.company for p in kept})
        ],
    )
    conn.close()
    skipped = [p for p in postings if not p.in_scope]
    print(f"seeded {new} new / {updated} updated postings")
    for p in skipped:
        print(f"  skipped: {p.title} ({p.role_family}/{p.seniority})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
