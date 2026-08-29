"""Rules-first classifier, with an optional Claude pass for the ambiguous tail.

The rules do the heavy lifting: a keyword prefilter drops ~95% of postings
before anything expensive happens, then title and body patterns decide role
family, seniority, and hire type. Claude is only asked about postings the
rules could not confidently place, which keeps the refresh cheap.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable

import yaml

from .models import Posting

CONFIG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config")
YEARS_RE = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?years?", re.I)


@dataclass
class Taxonomy:
    raw: dict

    @property
    def families(self) -> list[dict]:
        return self.raw["role_families"]

    @property
    def scope(self) -> dict:
        return self.raw["scope"]

    @property
    def seniority(self) -> dict:
        return self.raw["seniority"]

    @property
    def internship(self) -> dict:
        return self.raw["internship"]

    @property
    def locations(self) -> dict:
        return self.raw["locations"]

    @property
    def start_timing(self) -> dict:
        return self.raw.get("start_timing", {})


@lru_cache(maxsize=1)
def load_taxonomy(path: str | None = None) -> Taxonomy:
    path = path or os.path.join(CONFIG_DIR, "taxonomy.yaml")
    with open(path, encoding="utf-8") as fh:
        return Taxonomy(yaml.safe_load(fh))


@lru_cache(maxsize=4096)
def _compile(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.I)


def _any_match(patterns: Iterable[str], text: str) -> str | None:
    for pat in patterns:
        if _compile(pat).search(text):
            return pat
    return None


# --------------------------------------------------------------------------
# Individual decisions
# --------------------------------------------------------------------------


def role_family(
    title: str,
    tax: Taxonomy,
    enabled: set[str] | None = None,
    industry: str = "",
) -> str:
    for fam in tax.families:
        if enabled is not None and fam["name"] not in enabled:
            continue
        if _any_match(fam.get("title_not_any", []), title):
            continue  # belongs to a later, more specific family
        patterns = list(fam.get("title_any", []))
        by_industry = fam.get("industry_title_any") or {}
        if industry and industry in by_industry:
            patterns += by_industry[industry]
        if _any_match(patterns, title):
            return fam["name"]
    return "Unclassified"


def hire_type(title: str, body: str, tax: Taxonomy, hint: str = "") -> str:
    if _any_match(tax.internship["title_any"], title):
        return "internship"
    if hint:
        return hint
    return "full_time"


def max_years_required(body: str) -> int | None:
    """Largest 'N years' figure mentioned in the posting body."""
    hits = [int(m.group(1)) for m in YEARS_RE.finditer(body or "")]
    hits = [h for h in hits if h <= 25]
    return max(hits) if hits else None


def seniority(
    title: str, body: str, tax: Taxonomy, hint: str = ""
) -> tuple[str, str]:
    """Return (seniority, reason).

    `hint` is the board's own experience label, where it publishes one. It
    beats the body-text rules but not an explicitly senior title — boards do
    mislabel, and "Assistant Director of Analytics" tagged Intern is not an
    entry-level opening.
    """
    rules = tax.seniority
    hit = _any_match(rules["senior_title_any"], title)
    if hit:
        return "senior", f"title matched senior pattern /{hit}/"

    hit = _any_match(rules["senior_body_any"], body)
    if hit:
        return "mid", f"description matched /{hit}/"

    if hint:
        return hint, f"board labels this posting '{hint}'"

    years = max_years_required(body)
    cap = tax.scope.get("max_years_experience", 3)
    if years is not None and years > cap:
        return "mid", f"description asks for {years}+ years (cap {cap})"

    hit = _any_match(rules["entry_title_any"], title)
    if hit:
        return "entry", f"title matched entry pattern /{hit}/"

    hit = _any_match(rules["entry_body_any"], body)
    if hit:
        return "entry", f"description matched /{hit}/"

    if years is not None and years <= cap:
        return "entry", f"description asks for {years} years (within cap {cap})"

    return "unknown", "no seniority signal in title or description"


TIER_ORDER = ["target", "other_texas", "outside"]


def location_bucket(location: str, tax: Taxonomy) -> tuple[str, str]:
    """Return (bucket, tier) for a raw location string.

    Tiers are checked in order, so a Dallas role never falls through to the
    generic Texas bucket. An empty or unrecognized location is treated as
    outside the target area rather than quietly assumed local.
    """
    loc = (location or "").lower()
    if not loc:
        return "Unspecified", "outside"
    for tier in TIER_ORDER:
        for rule in tax.locations.get(tier, []):
            for frag in rule["any"]:
                if frag.lower() in loc:
                    return rule["bucket"], tier
    return "Outside Texas", "outside"


def start_timing(title: str, body: str, tax: Taxonomy) -> str:
    """'next_cycle' for programs recruiting ahead, otherwise 'now'."""
    text = f"{title} {body}"
    if _any_match(tax.start_timing.get("next_cycle_any", []), text):
        return "next_cycle"
    return "now"


# --------------------------------------------------------------------------
# Pipeline entry points
# --------------------------------------------------------------------------


def prefilter(posting: Posting, tax: Taxonomy, enabled: set[str] | None = None) -> bool:
    """Cheap title-only gate, run before descriptions are fetched."""
    return (
        role_family(posting.title, tax, enabled, posting.industry) != "Unclassified"
    )


def classify(
    posting: Posting, tax: Taxonomy, enabled: set[str] | None = None
) -> Posting:
    body = posting.description or ""
    posting.role_family = role_family(posting.title, tax, enabled, posting.industry)
    posting.hire_type = hire_type(posting.title, body, tax, posting.hire_type_hint)
    posting.seniority, posting.scope_reason = seniority(
        posting.title, body, tax, posting.level_hint
    )
    posting.location_bucket, posting.location_tier = location_bucket(
        posting.location, tax
    )
    posting.start_timing = start_timing(posting.title, body, tax)

    # Some boards state an end date outright; only fall back to parsing text.
    posting.deadline = posting.deadline or find_deadline(body)

    allowed_sen = set(tax.scope["allowed_seniority"])
    allowed_hire = set(tax.scope["allowed_hire_types"])
    relevant = (
        posting.role_family != "Unclassified"
        and posting.hire_type in allowed_hire
    )
    if relevant and posting.seniority in allowed_sen:
        posting.in_scope, posting.confidence = True, "confident"
    elif relevant and posting.seniority == "unknown":
        # Right role, right hire type, but nothing in the posting says what
        # experience level it wants. Kept, flagged, shown separately.
        posting.in_scope, posting.confidence = True, "borderline"
    else:
        posting.in_scope, posting.confidence = False, "confident"
    return posting


# --------------------------------------------------------------------------
# Application deadlines
# --------------------------------------------------------------------------

MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun",
         "jul", "aug", "sep", "oct", "nov", "dec"],
        start=1,
    )
}
_DATE = (
    r"(?:(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
    r"(?P<day>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<year>\d{4})"
    r"|(?P<m2>\d{1,2})/(?P<d2>\d{1,2})/(?P<y2>\d{2,4}))"
)
DEADLINE_PATTERNS = [
    re.compile(p, re.I)
    for p in (
        rf"appl(?:y|ications?)\s+(?:by|before|due(?:\s+by)?)\s*:?\s*{_DATE}",
        rf"applications?\s+(?:will\s+)?close[sd]?(?:\s+on)?\s*:?\s*{_DATE}",
        rf"application\s+deadline\s*(?:is|:)?\s*{_DATE}",
        rf"deadline\s+to\s+apply\s*(?:is|:)?\s*{_DATE}",
        rf"closing\s+date\s*(?:is|:)?\s*{_DATE}",
        rf"posting\s+(?:will\s+)?close[sd]?(?:\s+on)?\s*:?\s*{_DATE}",
        rf"accepting\s+applications?\s+(?:un)?til\s*:?\s*{_DATE}",
    )
]


def find_deadline(body: str) -> str:
    """Return an ISO date if the posting states an application deadline.

    Only works where we actually have description text — boards that return
    titles only (Workday's list API) will rarely yield one.
    """
    if not body:
        return ""
    for pattern in DEADLINE_PATTERNS:
        m = pattern.search(body)
        if not m:
            continue
        g = m.groupdict()
        try:
            if g.get("mon"):
                month = MONTHS[g["mon"].lower()[:3]]
                day, year = int(g["day"]), int(g["year"])
            else:
                month, day = int(g["m2"]), int(g["d2"])
                year = int(g["y2"])
                year += 2000 if year < 100 else 0
            if not (1 <= month <= 12 and 1 <= day <= 31 and 2020 <= year <= 2100):
                continue
            return f"{year:04d}-{month:02d}-{day:02d}"
        except (ValueError, KeyError):
            continue
    return ""


# --------------------------------------------------------------------------
# Optional Claude pass
# --------------------------------------------------------------------------

PROMPT = """You are sorting job postings for a board aimed at students and \
new graduates looking for business intelligence, analytics, strategy, and AI \
roles.

For each posting decide:
- role_family: one of {families}, or "Unclassified" if it is none of them.
- seniority: "entry" if a candidate with 0-{cap} years of experience (including \
a graduating student) could plausibly be hired, otherwise "mid" or "senior".
- hire_type: "full_time" or "internship".

Answer with a JSON array, one object per posting, in the same order, with keys \
id, role_family, seniority, hire_type. No prose.

Postings:
{payload}"""


def claude_pass(
    postings: list[Posting], tax: Taxonomy, model: str = "claude-sonnet-4-5"
) -> int:
    """Re-classify ambiguous postings with Claude. Returns count updated.

    No-ops (returns 0) when ANTHROPIC_API_KEY is unset or the SDK is missing,
    so the pipeline runs fine on rules alone.
    """
    if not postings:
        return 0
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return 0
    try:
        import anthropic
    except ImportError:
        return 0

    client = anthropic.Anthropic()
    families = [f["name"] for f in tax.families]
    cap = tax.scope.get("max_years_experience", 3)
    updated = 0

    for batch in _chunks(postings, 20):
        payload = json.dumps(
            [
                {
                    "id": p.key,
                    "company": p.company,
                    "title": p.title,
                    "excerpt": (p.description or "")[:900],
                }
                for p in batch
            ],
            indent=1,
        )
        try:
            resp = client.messages.create(
                model=model,
                max_tokens=2000,
                messages=[
                    {
                        "role": "user",
                        "content": PROMPT.format(
                            families=families, cap=cap, payload=payload
                        ),
                    }
                ],
            )
            text = resp.content[0].text.strip()
            text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
            verdicts = {v["id"]: v for v in json.loads(text)}
        except Exception as exc:  # noqa: BLE001 - never let Claude break a refresh
            print(f"  claude pass failed for one batch: {exc}")
            continue

        by_key = {p.key: p for p in batch}
        allowed_sen = set(tax.scope["allowed_seniority"])
        allowed_hire = set(tax.scope["allowed_hire_types"])
        for key, verdict in verdicts.items():
            p = by_key.get(key)
            if not p:
                continue
            p.role_family = verdict.get("role_family", p.role_family)
            p.seniority = verdict.get("seniority", p.seniority)
            p.hire_type = verdict.get("hire_type", p.hire_type)
            p.classified_by = "claude"
            p.scope_reason = "classified by Claude (rules were inconclusive)"
            p.in_scope = (
                p.role_family != "Unclassified"
                and p.seniority in allowed_sen
                and p.hire_type in allowed_hire
            )
            # Claude gave a real verdict, so it is no longer borderline.
            p.confidence = "confident"
            updated += 1
    return updated


def _chunks(seq: list, n: int):
    for i in range(0, len(seq), n):
        yield seq[i : i + n]
