"""Ashby public posting API.

https://api.ashbyhq.com/posting-api/job-board/<org>?includeCompensation=true
"""

from __future__ import annotations

from ..models import Posting
from . import SourceError
from ._http import clean_text, get_json

BASE = "https://api.ashbyhq.com/posting-api/job-board/{token}"


def probe(token: str) -> int:
    data = get_json(BASE.format(token=token))
    if not isinstance(data, dict) or "jobs" not in data:
        raise SourceError(f"ashby: unexpected payload for {token}")
    return len(data["jobs"])


def fetch(company: dict) -> list[Posting]:
    data = get_json(BASE.format(token=company["token"]))
    out: list[Posting] = []
    for job in data.get("jobs", []) if isinstance(data, dict) else []:
        out.append(
            Posting(
                company=company["name"],
                company_slug=company["slug"],
                industry=company["industry"],
                title=(job.get("title") or "").strip(),
                url=job.get("jobUrl") or job.get("applyUrl") or "",
                source="ashby",
                external_id=str(job.get("id", "")),
                location=job.get("location", "") or "",
                department=job.get("department", "") or job.get("team", "") or "",
                description=clean_text(
                    job.get("descriptionPlain") or job.get("descriptionHtml") or ""
                ),
                posted_at=(job.get("publishedAt") or "")[:10],
            )
        )
    return out
