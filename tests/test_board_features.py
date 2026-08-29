"""Tests for deadlines, duplicate merging, and confidence tiers (no network).

Run: python tests/test_board_features.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.classify import classify, find_deadline, load_taxonomy  # noqa: E402
from src.models import Posting  # noqa: E402
from src.render_site import merge_duplicates  # noqa: E402

TAX = load_taxonomy()


def make(title, desc="", location="Dallas, TX"):
    return Posting(
        company="Test Co", company_slug="test", industry="corporate",
        title=title, url="https://example.com/job", source="greenhouse",
        description=desc, location=location,
    )


def test_deadline_formats():
    cases = {
        "Applications close on October 15, 2026.": "2026-10-15",
        "Apply by 9/5/2026 to be considered.": "2026-09-05",
        "Application deadline is Nov 3, 2026": "2026-11-03",
        "Deadline to apply: December 1, 2026": "2026-12-01",
        "The posting will close on Jan 9, 2027.": "2027-01-09",
        "Accepting applications until 03/14/27": "2027-03-14",
        "Closing date: Feb 28, 2027": "2027-02-28",
    }
    for text, want in cases.items():
        got = find_deadline(text)
        assert got == want, f"{text!r}: got {got!r}, want {want}"


def test_deadline_ignores_noise():
    noise = [
        "",
        "We have been in business since 1998.",
        "You will work on 2026 planning cycles.",
        "Apply by submitting your resume and cover letter.",
        "Salary 90,000 - 110,000 per year.",
    ]
    for text in noise:
        assert find_deadline(text) == "", f"false positive on {text!r}"


def test_deadline_rejects_impossible_dates():
    assert find_deadline("Apply by 13/45/2026") == ""
    assert find_deadline("Applications close on Oct 15, 1823") == ""


def test_confidence_tiers():
    confident = classify(make("Data Analyst", "0-2 years of experience."), TAX)
    assert confident.in_scope and confident.confidence == "confident"

    # Right family and metro, but nothing states an experience level.
    borderline = classify(make("Data Scientist", "Join our data team."), TAX)
    assert borderline.in_scope, "borderline roles are kept, not dropped"
    assert borderline.confidence == "borderline", borderline.scope_reason

    rejected = classify(make("Senior Data Analyst", "8 years."), TAX)
    assert not rejected.in_scope


def _row(**kw):
    base = {
        "company_slug": "astros", "company": "Houston Astros",
        "title": "Analyst, Baseball Research", "source": "greenhouse",
        "status": "open", "first_seen": "2026-08-20T00:00:00+00:00",
        "deadline": "", "url": "https://greenhouse/1",
    }
    base.update(kw)
    return base


def test_merge_matches_across_punctuation():
    merged = merge_duplicates([
        _row(),
        _row(source="teamworkonline", title="Analyst - Baseball  Research",
             url="https://two/2", first_seen="2026-08-10T00:00:00+00:00"),
    ])
    assert len(merged) == 1, f"expected one merged row, got {len(merged)}"
    row = merged[0]
    assert row["source"] == "greenhouse", "should prefer the company's own board"
    assert row["url"] == "https://greenhouse/1"
    assert row["first_seen"].startswith("2026-08-10"), "keeps earliest first_seen"
    assert row["also_on"] == ["TeamWork Online"], row["also_on"]


def test_merge_keeps_a_deadline_from_either_copy():
    merged = merge_duplicates([
        _row(),
        _row(source="teamworkonline", deadline="2026-10-01", url="https://two/2"),
    ])
    assert merged[0]["deadline"] == "2026-10-01"


def test_merge_leaves_distinct_roles_alone():
    merged = merge_duplicates([
        _row(title="Analyst, Baseball Research"),
        _row(title="Analyst, Business Strategy", url="https://greenhouse/2"),
        _row(company_slug="rangers", company="Texas Rangers", url="https://greenhouse/3"),
    ])
    assert len(merged) == 3, "different titles and companies must not merge"
    assert all(r["also_on"] == [] for r in merged)


def test_merge_prefers_an_open_posting():
    merged = merge_duplicates([
        _row(status="closed", url="https://greenhouse/old"),
        _row(source="teamworkonline", status="open", url="https://two/live"),
    ])
    assert merged[0]["status"] == "open"
    assert merged[0]["url"] == "https://two/live"


def test_workday_multi_location_label():
    from src.sources.workday import normalize_location

    assert normalize_location("3 Locations") == "Multiple locations (3)"
    assert normalize_location("  12 locations ") == "Multiple locations (12)"
    # Real place names must survive untouched.
    assert normalize_location("Houston, Texas") == "Houston, Texas"
    assert normalize_location("Plano, Texas") == "Plano, Texas"
    assert normalize_location(None) == ""


def test_oracle_payload_parsing():
    from src.sources import oracle

    company = {
        "name": "Dell", "slug": "dell", "industry": "corporate",
        "host": "example.com", "site_number": "CX_1001", "site_path": "careers",
    }
    url = oracle._url(company, offset=50)
    assert "siteNumber=CX_1001" in url and "offset=50" in url, url

    payload = {
        "items": [{
            "TotalJobsCount": 457,
            "requisitionList": [{
                "Id": "R288068",
                "Title": "Data Analyst, Sales Strategy",
                "PrimaryLocation": "Austin, TX, United States",
                "PostedDate": "2026-08-28",
                "PostingEndDate": "2026-10-01",
                "ShortDescriptionStr": "<p>0-2 years of experience.</p>",
                "JobFamily": "Analytics",
            }],
        }]
    }
    block = oracle._unwrap(payload)
    assert block["TotalJobsCount"] == 457
    job = block["requisitionList"][0]
    assert job["PostingEndDate"] == "2026-10-01", "end date is stated outright"

    # An explicitly stated deadline must survive classification.
    p = make("Data Analyst", "0-2 years of experience.", "Austin, TX")
    p.deadline = "2026-10-01"
    classify(p, TAX)
    assert p.deadline == "2026-10-01", "board-supplied deadline was overwritten"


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
