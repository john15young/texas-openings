"""SmartRecruiters public postings API.

https://api.smartrecruiters.com/v1/companies/<company>/postings?limit=100&offset=0
Descriptions require a second call per posting, so we only pull them for
postings whose title survives the cheap keyword prefilter.
"""

from __future__ import annotations

from ..models import Posting
from . import SourceError
from ._http import clean_text, get_json

LIST = "https://api.smartrecruiters.com/v1/companies/{token}/postings"
DETAIL = "https://api.smartrecruiters.com/v1/companies/{token}/postings/{pid}"
PAGE = 100
MAX_PAGES = 20


def probe(token: str) -> int:
    data = get_json(LIST.format(token=token), params={"limit": 10})
    if not isinstance(data, dict) or "content" not in data:
        raise SourceError(f"smartrecruiters: unexpected payload for {token}")
    return int(data.get("totalFound", len(data["content"])))


def fetch(company: dict) -> list[Posting]:
    token = company["token"]
    out: list[Posting] = []
    for page in range(MAX_PAGES):
        data = get_json(
            LIST.format(token=token), params={"limit": PAGE, "offset": page * PAGE}
        )
        items = data.get("content", []) if isinstance(data, dict) else []
        if not items:
            break
        for job in items:
            loc = job.get("location") or {}
            location = ", ".join(
                x for x in [loc.get("city"), loc.get("region"), loc.get("country")] if x
            )
            dept = (job.get("department") or {}).get("label", "")
            out.append(
                Posting(
                    company=company["name"],
                    company_slug=company["slug"],
                    industry=company["industry"],
                    title=(job.get("name") or "").strip(),
                    url=(job.get("ref") or "").replace(
                        "api.smartrecruiters.com/v1/companies",
                        "jobs.smartrecruiters.com",
                    )
                    or f"https://jobs.smartrecruiters.com/{token}/{job.get('id','')}",
                    source="smartrecruiters",
                    external_id=str(job.get("id", "")),
                    location=location,
                    department=dept,
                    description="",  # hydrated later, see hydrate()
                    posted_at=(job.get("releasedDate") or "")[:10],
                )
            )
        if len(items) < PAGE:
            break
    return out


def hydrate(company: dict, posting: Posting) -> None:
    """Fetch the full description for one posting (called after prefilter)."""
    try:
        data = get_json(
            DETAIL.format(token=company["token"], pid=posting.external_id)
        )
    except SourceError:
        return
    sections = ((data.get("jobAd") or {}).get("sections") or {})
    chunks = [
        (sections.get(k) or {}).get("text", "")
        for k in ("jobDescription", "qualifications", "companyDescription")
    ]
    posting.description = clean_text(" ".join(c for c in chunks if c))
