#!/usr/bin/env python3
"""Check every board in config/companies.yaml and report what is live.

    python scripts/validate_boards.py            # report only
    python scripts/validate_boards.py --fix      # try alternate slugs, rewrite config
    python scripts/validate_boards.py --only nike,target

Run this before your first refresh, and any time a company starts returning
zero postings. ATS tokens change when companies migrate boards.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

from src.sources import PROBE_TAKES_COMPANY, PROBES, SourceError  # noqa: E402

CONFIG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config",
    "companies.yaml",
)

GREEN, RED, YELLOW, RESET = "\033[32m", "\033[31m", "\033[33m", "\033[0m"


def slug_candidates(company: dict) -> list[str]:
    """Plausible alternate board tokens for a company name."""
    name = company["name"]
    base = re.sub(r"[^a-z0-9 ]", "", name.lower())
    words = base.split()
    joined = "".join(words)
    out = [
        company.get("token", ""),
        joined,
        "".join(words[:1]),
        "-".join(words),
        joined + "inc",
        joined + "careers",
        company["slug"],
    ]
    seen, uniq = set(), []
    for c in out:
        if c and c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq


def probe(company: dict) -> tuple[dict, str, int | None, str]:
    """Return (company, state, count, detail). state: ok | empty | broken."""
    source = company["source"]
    fn = PROBES.get(source)
    if fn is None:
        return company, "broken", None, f"unknown source '{source}'"

    arg = company if source in PROBE_TAKES_COMPANY else company.get("token", "")
    try:
        n = fn(arg)
    except SourceError as exc:
        return company, "broken", None, str(exc)
    except Exception as exc:  # noqa: BLE001
        return company, "broken", None, f"{type(exc).__name__}: {exc}"
    if n == 0:
        return company, "empty", 0, "board responded but lists no jobs"
    return company, "ok", n, ""


def try_alternates(company: dict) -> tuple[str, int] | None:
    """For token-based boards, look for a slug that works."""
    if company["source"] in PROBE_TAKES_COMPANY:
        return None  # nothing sluggable to guess - these are fixed by hand
    fn = PROBES[company["source"]]
    for cand in slug_candidates(company)[1:]:
        try:
            n = fn(cand)
            if n:
                return cand, n
        except Exception:  # noqa: BLE001
            continue
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=CONFIG)
    ap.add_argument("--fix", action="store_true", help="rewrite config with working slugs")
    ap.add_argument("--only", default="", help="comma-separated slugs to check")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as fh:
        raw = fh.read()
    cfg = yaml.safe_load(raw)

    companies = cfg["companies"]
    if args.only:
        wanted = {s.strip() for s in args.only.split(",")}
        companies = [c for c in companies if c["slug"] in wanted]

    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(probe, c) for c in companies]
        for fut in as_completed(futures):
            results.append(fut.result())

    results.sort(key=lambda r: (r[1] != "ok", r[0]["industry"], r[0]["name"]))
    fixes: list[tuple[str, str, str]] = []
    counts = {"ok": 0, "empty": 0, "broken": 0}

    print(f"\nchecking {len(companies)} boards\n")
    for company, state, n, detail in results:
        counts[state] += 1
        label = f"{company['name']} ({company['source']})"
        if state == "ok":
            print(f"{GREEN}  ok    {RESET}{label:<44} {n:>5} jobs")
            continue

        color = YELLOW if state == "empty" else RED
        print(f"{color}  {state:<6}{RESET}{label:<44} {detail}")

        alt = try_alternates(company)
        if alt:
            token, n = alt
            print(f"         -> try token '{token}' ({n} jobs)")
            fixes.append((company["slug"], company.get("token", ""), token))
        elif company["source"] == "workday":
            print(
                "         -> open the careers page and copy host/site from the URL, "
                "e.g. https://HOST/en-US/SITE  (see src/sources/workday.py)"
            )
        elif company["source"] == "teamworkonline":
            print(
                "         -> the site's card markup may have changed; check the "
                "selectors at the top of src/sources/teamworkonline.py"
            )

    print(
        f"\n{counts['ok']} live, {counts['empty']} empty, {counts['broken']} broken"
    )

    if fixes and args.fix:
        for slug, old, new in fixes:
            raw = re.sub(
                rf"(slug: {re.escape(slug)},.*?token: ){re.escape(old)}\b",
                rf"\g<1>{new}",
                raw,
            )
        with open(args.config, "w", encoding="utf-8") as fh:
            fh.write(raw)
        print(f"rewrote {len(fixes)} tokens in {args.config}")
    elif fixes:
        print("re-run with --fix to apply the suggested tokens")

    return 0 if counts["broken"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
