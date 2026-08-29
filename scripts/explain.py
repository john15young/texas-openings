#!/usr/bin/env python3
"""Show what a company's board actually contains, and why each posting was
kept or dropped. Answers the question "is my filter too strict, or is nobody
hiring?" without you having to read the code.

    python scripts/explain.py mckesson              # every posting, with verdicts
    python scripts/explain.py mckesson --texas      # only Texas-located ones
    python scripts/explain.py mckesson --near-miss  # the ones that almost made it
    python scripts/explain.py --list                # company slugs you can pass

Nothing is written to the database; this only fetches and classifies.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
from collections import Counter

# Let `| head` close the pipe quietly instead of raising BrokenPipeError.
try:
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
except (AttributeError, ValueError):  # not available on Windows
    pass

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.classify import classify, load_taxonomy, prefilter, role_family  # noqa: E402
from src.pipeline import load_companies  # noqa: E402
from src.sources import REGISTRY, SourceError  # noqa: E402
from src.sources import smartrecruiters as sr  # noqa: E402
from src.sources import workday as wd  # noqa: E402

GREEN, RED, YELLOW, DIM, RESET = (
    "\033[32m", "\033[31m", "\033[33m", "\033[2m", "\033[0m"
)


def verdict(p) -> tuple[str, str, str]:
    """Return (colour, label, reason)."""
    if p.in_scope and p.confidence == "confident":
        return GREEN, "KEEP", p.scope_reason
    if p.in_scope:
        return YELLOW, "MAYBE", p.scope_reason
    if p.role_family == "Unclassified":
        return DIM, "not a match", "title is not BI / analytics / strategy / AI"
    if p.hire_type != "full_time":
        return RED, "dropped", f"hire type is {p.hire_type}"
    return RED, "dropped", p.scope_reason


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("slug", nargs="?", help="company slug from companies.yaml")
    ap.add_argument("--list", action="store_true", help="list company slugs")
    ap.add_argument("--texas", action="store_true", help="only Texas locations")
    ap.add_argument("--near-miss", action="store_true",
                    help="only postings whose title matched but were dropped")
    ap.add_argument("--limit", type=int, default=200)
    args = ap.parse_args()

    cfg = load_companies()
    companies = {c["slug"]: c for c in cfg["companies"]}

    if args.list or not args.slug:
        for slug, c in sorted(companies.items()):
            state = "" if c.get("enabled", True) else "  (disabled)"
            print(f"  {slug:<20} {c['name']}{state}")
        return 0

    company = companies.get(args.slug)
    if not company:
        print(f"no company with slug {args.slug!r}; try --list")
        return 1

    tax = load_taxonomy()
    enabled = set(cfg.get("settings", {}).get("families", []))
    fetch = REGISTRY.get(company["source"])
    if not fetch:
        print(f"unknown source {company['source']}")
        return 1

    print(f"\nfetching {company['name']} ({company['source']})...")
    try:
        postings = fetch(company)
    except SourceError as exc:
        print(f"  failed: {exc}")
        return 1

    # Same enrichment the pipeline does, so verdicts match what the board shows.
    candidates = [p for p in postings if prefilter(p, tax, enabled)]
    if company["source"] == "smartrecruiters":
        for p in candidates:
            sr.hydrate(company, p)
    if company["source"] == "workday":
        for p in candidates:
            if p.location.startswith("Multiple locations"):
                wd.resolve(company, p)
    for p in postings:
        classify(p, tax, enabled)

    rows = postings
    if args.texas:
        rows = [p for p in rows if p.location_tier in ("target", "other_texas")]
    if args.near_miss:
        rows = [p for p in rows if p.role_family != "Unclassified" and not p.in_scope]

    counts = Counter()
    print(f"{len(postings)} postings on the board")
    if args.texas:
        print(f"{len(rows)} of them in Texas")
    print()

    for p in rows[: args.limit]:
        colour, label, reason = verdict(p)
        counts[label] += 1
        loc = (p.location or "?")[:34]
        print(f"{colour}{label:<12}{RESET}{p.title[:58]:<60}{DIM}{loc}{RESET}")
        if label in ("dropped", "MAYBE") and reason:
            print(f"{DIM}            ^ {reason[:100]}{RESET}")

    if len(rows) > args.limit:
        print(f"\n... {len(rows) - args.limit} more (raise --limit to see them)")

    print(f"\n{DIM}{'-' * 60}{RESET}")
    for label in ("KEEP", "MAYBE", "dropped", "not a match"):
        if counts[label]:
            print(f"  {label:<14} {counts[label]}")

    tx = [p for p in postings if p.location_tier in ("target", "other_texas")]
    fams = Counter(p.role_family for p in tx if p.role_family != "Unclassified")
    print(f"\n  {len(tx)} Texas postings of any kind on this board")
    if fams:
        print("  Texas postings by role family: " +
              ", ".join(f"{k} {v}" for k, v in fams.most_common()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
