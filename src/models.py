"""Core data model for a normalized job posting."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Posting:
    """One job posting, normalized across every ATS we scrape."""

    company: str
    company_slug: str
    industry: str
    title: str
    url: str
    source: str                      # greenhouse | lever | ashby | smartrecruiters | workday
    external_id: str = ""
    location: str = ""
    location_bucket: str = "Unspecified"  # normalized region bucket
    location_tier: str = "outside"        # target | other_texas | outside
    start_timing: str = "now"             # now | next_cycle (2027 program)
    department: str = ""
    description: str = ""            # plain text, truncated
    posted_at: str = ""              # ISO date if the ATS gives us one

    # Some boards label experience level themselves (TeamWork Online tags every
    # listing Intern / Entry Level / Manager / ...). When set, these are trusted
    # over the body-text rules, though an explicitly senior title still wins.
    level_hint: str = ""             # entry | senior | intern
    hire_type_hint: str = ""         # full_time | internship | part_time

    # Source-internal handle (Workday's externalPath), used to look a posting
    # up again without re-deriving it from the URL. Not persisted.
    raw_path: str = ""

    # Which config entry produced this posting. Same as company_slug for
    # single-company sources; for an aggregator feed one entry yields many
    # companies, and this is what close-on-disappear keys off.
    feed: str = ""

    # Filled in by the classifier
    role_family: str = "Unclassified"
    seniority: str = "unknown"       # entry | mid | senior | intern | unknown
    hire_type: str = "unknown"       # full_time | internship | unknown
    in_scope: bool = False
    confidence: str = "confident"    # confident | borderline
    deadline: str = ""               # ISO date, when the posting states one
    scope_reason: str = ""
    classified_by: str = "rules"     # rules | claude

    # Lifecycle, tracked by the store
    first_seen: str = field(default_factory=_now)
    last_seen: str = field(default_factory=_now)
    status: str = "open"             # open | closed

    @property
    def key(self) -> str:
        """Stable identity for a posting across refreshes."""
        raw = f"{self.company_slug}|{self.source}|{self.external_id or self.url}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["key"] = self.key
        return d
