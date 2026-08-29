"""Classifier tests. Run: python -m pytest tests -q  (or python tests/test_classify.py)"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.classify import (  # noqa: E402
    classify,
    load_taxonomy,
    location_bucket,
    seniority,
    start_timing,
)
from src.models import Posting  # noqa: E402

TAX = load_taxonomy()


def make(title, desc="", location="New York, NY"):
    return Posting(
        company="Test Co", company_slug="test", industry="retail",
        title=title, url="https://example.com/job", source="greenhouse",
        description=desc, location=location,
    )


KEEP = [
    ("Business Intelligence Analyst", "Bachelor's degree required. 1-2 years."),
    ("Data Analyst, Merchandising", "Recent grad welcome."),
    ("Associate Consultant", "Entry-level role for graduating seniors."),
    ("Strategy & Operations Analyst", "0-2 years of experience."),
    ("Analyst, Fan Insights", "1-3 years of experience preferred."),
    ("AI Engineer, Early Career", "Bachelor's degree expected."),
    ("Data Scientist I", "New graduates encouraged to apply."),
    ("Data & Analytics Coordinator", "Entry-level."),
    ("Coordinator, Basketball Research", "0-2 years."),
]

DROP = [
    ("Senior Data Analyst", "5+ years of experience."),
    ("Director of Business Intelligence", ""),
    ("Data Analyst II", "3-5 years."),
    ("Software Engineer, Backend", "Entry level."),
    ("Warehouse Associate", "No experience needed."),
    ("Manager, Strategy", "Manage a team of five analysts."),
    ("Data Analyst Intern", "Summer 2027 internship."),
    ("Analytics Lead", "7+ years"),
    ("Staff Machine Learning Engineer", ""),
    # "Data" false positives: infrastructure and support roles, not analytics.
    ("Analyst, IT Data Center Operations, Round Rock, TX", "Entry-level."),
    ("Analyst, IT Data Center Operations - Weekend Night Shift", ""),
    ("NOC Network Analyst", "0-2 years."),
    ("Service Desk Analyst", "Entry-level."),
    ("Data Entry Analyst", "No experience needed."),
]


def test_keeps():
    for title, desc in KEEP:
        p = classify(make(title, desc), TAX)
        assert p.in_scope, f"should keep: {title} -> {p.role_family}/{p.seniority} ({p.scope_reason})"


def test_drops():
    for title, desc in DROP:
        p = classify(make(title, desc), TAX)
        assert not p.in_scope, f"should drop: {title} -> {p.role_family}/{p.seniority}"


def test_executive_is_seniority_not_subject_matter():
    # Real title from McKesson: "executive" here names the subject, not a level.
    keep = classify(
        make("Executive Compensation & AI Strategy Consultant", "0-2 years."), TAX
    )
    assert keep.in_scope, keep.scope_reason
    # But a genuine executive-level title still goes.
    drop = classify(make("Executive Director, Analytics", ""), TAX)
    assert not drop.in_scope


def test_real_senior_titles_are_dropped():
    # Every one of these is a live Texas posting the board correctly rejected.
    for title in (
        "Sr. Business Analyst - Finance Systems",
        "Senior Business Intelligence Analyst",
        "Director, Segment Strategy (Pharmaceutical)",
        "Sr. Manager, Business Intelligence",
        "Principal, Payer & Risk Bearer Strategy",
        "Lead Data Scientist",
        "Lead Business Strategy",
        "Associate Director - Digital Consumer Sales",
    ):
        assert not classify(make(title, ""), TAX).in_scope, title


def test_years_cap():
    assert seniority("Data Analyst", "We want 8 years of experience", TAX)[0] != "entry"
    assert seniority("Data Analyst", "2 years of experience", TAX)[0] == "entry"


def test_location_buckets():
    cases = {
        "Dallas, TX": ("Dallas–Fort Worth", "target"),
        "Plano, Texas": ("Dallas–Fort Worth", "target"),
        "Fort Worth, TX": ("Dallas–Fort Worth", "target"),
        "Austin, TX": ("Austin", "target"),
        "Houston, TX": ("Houston", "target"),
        "The Woodlands, TX": ("Houston", "target"),
        "San Antonio, TX": ("San Antonio", "other_texas"),
        "El Paso, TX": ("Elsewhere in Texas", "other_texas"),
        "Remote - US": ("Remote", "outside"),
        "New York, NY": ("Outside Texas", "outside"),
        "Burbank, CA": ("Outside Texas", "outside"),
        "London, UK": ("Outside Texas", "outside"),
        "": ("Unspecified", "outside"),
    }
    for raw, want in cases.items():
        got = location_bucket(raw, TAX)
        assert got == want, f"{raw!r}: got {got}, want {want}"


def test_texas_metros_beat_generic_texas():
    # A target metro must not fall through to the catch-all Texas bucket.
    for raw in ("Irving, TX", "Round Rock, TX", "Sugar Land, TX"):
        assert location_bucket(raw, TAX)[1] == "target", raw


def test_start_timing():
    now = [
        ("Data Analyst", "Apply today, immediate start."),
        ("Business Intelligence Analyst", "2 years of experience."),
    ]
    later = [
        ("Analyst, 2027 Start", ""),
        ("Data Analyst", "For candidates graduating in May 2027."),
        ("Business Analyst", "Part of our university recruiting program."),
        ("Associate Consultant", "Summer 2027 start date."),
        ("Analyst", "Our Analyst Development Program begins next summer."),
    ]
    for title, body in now:
        assert start_timing(title, body, TAX) == "now", title
    for title, body in later:
        assert start_timing(title, body, TAX) == "next_cycle", f"{title} / {body}"


def test_family_assignment():
    assert classify(make("Power BI Developer"), TAX).role_family == "Business Intelligence"
    assert classify(make("Corporate Strategy Analyst"), TAX).role_family == "Strategy"
    assert classify(make("Applied Scientist"), TAX).role_family == "AI / ML"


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
