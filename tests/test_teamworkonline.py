"""TeamWork Online parser tests, against a saved real results page (no network).

Run: python tests/test_teamworkonline.py
"""

from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from src.classify import classify, load_taxonomy  # noqa: E402
from src.sources import teamworkonline as two  # noqa: E402

TAX = load_taxonomy()
COMPANY = {"name": "TeamWork Online", "slug": "teamworkonline", "industry": "sports"}
HTML = open(
    os.path.join(HERE, "fixtures", "teamworkonline_page.html"), encoding="utf-8"
).read()


def parsed():
    return two.parse_page(HTML, COMPANY)


def test_skips_promo_cards():
    rows = parsed()
    assert len(rows) == 4, f"parsed {len(rows)} cards, want 4 (promo card skipped)"


def test_fields():
    by_id = {p.external_id: p for p in parsed()}
    spurs = by_id["2186062"]
    assert spurs.company == "San Antonio Spurs", spurs.company
    assert spurs.company_slug == "san-antonio-spurs", spurs.company_slug
    assert spurs.title == "Strategy & Analytics - Marketing Auto Coord", spurs.title
    assert spurs.location == "San Antonio, TX", spurs.location
    assert spurs.url.startswith("https://www.teamworkonline.com/"), spurs.url
    assert spurs.level_hint == "entry", spurs.level_hint
    assert spurs.industry == "sports"


def test_each_posting_keeps_its_own_org():
    orgs = {p.company for p in parsed()}
    assert orgs == {
        "Lansing Lugnuts", "San Antonio Spurs",
        "Los Angeles Rams", "Upper Valley Nighthawks",
    }, orgs


def test_classification():
    by_id = {p.external_id: classify(p, TAX) for p in parsed()}

    spurs = by_id["2186062"]
    assert spurs.in_scope, f"Spurs strategy role should be kept: {spurs.scope_reason}"
    assert spurs.role_family == "Strategy", spurs.role_family

    rams = by_id["2182823"]
    assert not rams.in_scope, "internship should be filtered out"
    assert rams.hire_type == "internship", rams.hire_type

    # Board says "Intern", title says Assistant Director. Title wins.
    nighthawks = by_id["2186704"]
    assert not nighthawks.in_scope, "senior title should beat the board's level label"
    assert nighthawks.seniority == "senior", nighthawks.seniority

    # Not an analytics/strategy role at all.
    lugnuts = by_id["2187931"]
    assert not lugnuts.in_scope
    assert lugnuts.role_family == "Unclassified", lugnuts.role_family


def test_search_url_shape():
    url = two._search_url("business intelligence", [98], 2)
    assert "employment_opportunity_search%5Bquery%5D=business+intelligence" in url, url
    assert "career_level_ids%5D%5B%5D=98" in url, url
    assert url.endswith("page=2"), url
    assert two._search_url("x", [98], 1).count("page=") == 0


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  pass  {name}")
            except AssertionError as exc:
                failures += 1
                print(f"  FAIL  {name}: {exc}")
    print("all tests passed" if not failures else f"{failures} test(s) failed")
    sys.exit(1 if failures else 0)
