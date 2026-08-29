"""Greenhouse public job board API.

Docs: https://developers.greenhouse.io/job-board.html
Board token is the slug in job-boards.greenhouse.io/<token>.
"""

from __future__ import annotations

from ..models import Posting
from . import SourceError
from ._http import clean_text, get_json

BASE = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"


def _url(token: str, content: bool = True) -> str:
    url = BASE.format(token=token)
    return f"{url}?content=true" if content else url


def probe(token: str) -> int:
    """Return the number of jobs on a board, or raise SourceError."""
    data = get_json(_url(token, content=False))
    if not isinstance(data, dict) or "jobs" not in data:
        raise SourceError(f"greenhouse: unexpected payload for {token}")
    return len(data["jobs"])


def fetch(company: dict) -> list[Posting]:
    token = company["token"]
    data = get_json(_url(token))
    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    out: list[Posting] = []
    for job in jobs:
        offices = job.get("offices") or []
        location = (job.get("location") or {}).get("name") or ", ".join(
            o.get("name", "") for o in offices if o.get("name")
        )
        departments = job.get("departments") or []
        out.append(
            Posting(
                company=company["name"],
                company_slug=company["slug"],
                industry=company["industry"],
                title=job.get("title", "").strip(),
                url=job.get("absolute_url", ""),
                source="greenhouse",
                external_id=str(job.get("id", "")),
                location=location,
                department=departments[0].get("name", "") if departments else "",
                description=clean_text(job.get("content")),
                posted_at=(job.get("updated_at") or job.get("first_published") or "")[:10],
            )
        )
    return out
