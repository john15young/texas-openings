"""Workday CXS search API.

Workday careers sites all expose the same JSON endpoint behind the UI:

    POST https://<host>/wday/cxs/<tenant>/<site>/jobs
    {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": ""}

To add a company, open its careers page and read the URL:

    https://nike.wd1.myworkdayjobs.com/en-US/nike
            ^host------------------^        ^site^
    tenant is the first label of the host ("nike")

Config entry:

    source: workday
    host: nike.wd1.myworkdayjobs.com
    tenant: nike
    site: nike
"""

from __future__ import annotations

import re

from ..models import Posting
from . import SourceError
from ._http import clean_text, get_json, post_json

PAGE = 20
MAX_PAGES = 75  # 1,500 postings per company ceiling


_COUNT_ONLY = re.compile(r"\s*(\d+)\s+locations?\s*", re.I)


def normalize_location(raw: str | None) -> str:
    """Workday reports "3 Locations" instead of naming cities on multi-site
    postings. Label that plainly so it does not read like a place name."""
    text = (raw or "").strip()
    m = _COUNT_ONLY.fullmatch(text)
    return f"Multiple locations ({m.group(1)})" if m else text


def _endpoint(company: dict) -> str:
    return "https://{host}/wday/cxs/{tenant}/{site}/jobs".format(**company)


def resolve(company: dict, posting: Posting) -> None:
    """Fill in a posting's real location, description, and deadline.

    The list endpoint hides all of these: a job open in several offices shows
    up as "5 Locations" with no description, which is how a Dallas role ends
    up looking like it is outside Texas. The detail endpoint has the lot:

        GET https://<host>/wday/cxs/<tenant>/<site><externalPath>

    Called only for postings that already passed the title filter, so this
    costs tens of requests per company, not thousands.
    """
    path = posting.raw_path
    if not path:
        return
    url = "https://{host}/wday/cxs/{tenant}/{site}".format(**company) + path
    try:
        info = (get_json(url) or {}).get("jobPostingInfo") or {}
    except SourceError:
        return  # keep the list-view values rather than dropping the posting

    places = [info.get("location") or ""] + list(info.get("additionalLocations") or [])
    places = [p for p in places if p]
    if places:
        posting.location = ", ".join(places)
    if info.get("jobDescription"):
        posting.description = clean_text(info["jobDescription"])
    if info.get("endDate"):
        posting.deadline = info["endDate"][:10]
    if info.get("startDate"):
        posting.posted_at = info["startDate"][:10]


def probe(company: dict) -> int:
    data = post_json(
        _endpoint(company),
        {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""},
    )
    if not isinstance(data, dict) or "jobPostings" not in data:
        raise SourceError(f"workday: unexpected payload for {company.get('slug')}")
    return int(data.get("total", 0))


def fetch(company: dict) -> list[Posting]:
    endpoint = _endpoint(company)
    search = company.get("search_text", "")
    base_url = "https://{host}/en-US/{site}".format(**company)
    out: list[Posting] = []
    total = None
    for page in range(MAX_PAGES):
        data = post_json(
            endpoint,
            {
                "appliedFacets": company.get("facets", {}),
                "limit": PAGE,
                "offset": page * PAGE,
                "searchText": search,
            },
        )
        if total is None:
            total = int(data.get("total", 0))
        items = data.get("jobPostings", []) or []
        if not items:
            break
        for job in items:
            path = job.get("externalPath", "")
            location = normalize_location(job.get("locationsText"))
            out.append(
                Posting(
                    company=company["name"],
                    company_slug=company["slug"],
                    industry=company["industry"],
                    title=(job.get("title") or "").strip(),
                    url=f"{base_url}{path}" if path.startswith("/") else path,
                    source="workday",
                    external_id=str(job.get("bulletFields", [""])[0] or path),
                    location=location,
                    department="",
                    # Workday's list view has no description; the title is all
                    # the rules see unless resolve() is called for this one.
                    description="",
                    posted_at="",
                    raw_path=path,
                )
            )
        if total is not None and (page + 1) * PAGE >= total:
            break
    return out
