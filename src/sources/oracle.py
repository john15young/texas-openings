"""Oracle Recruiting Cloud (ORC) — the "CandidateExperience" career sites.

Used by a lot of large employers, Dell among them. Unlike Workday, the list
endpoint returns descriptions and an explicit posting end date, so seniority
rules and deadline extraction work properly here.

To add a company, open its careers page and watch one network request, or
read the URL:

    https://enterpriseplatform.dell.com/hcmUI/CandidateExperience/en/sites/careers/jobs
           └────────── host ──────────┘                                    └site_path┘

The site *number* (CX_1001) is not in the URL — it appears in the page's
`recruitingCEJobRequisitions` request. Open the careers page with dev tools on
the Network tab and look for `siteNumber=CX_...`.

Config entry:

    source: oracle
    host: enterpriseplatform.dell.com
    site_number: CX_1001
    site_path: careers
"""

from __future__ import annotations

from ..models import Posting
from . import SourceError
from ._http import clean_text, get_json

PAGE = 50
MAX_PAGES = 40  # 2,000 postings per company ceiling
EXPAND = "requisitionList.workLocation,requisitionList.secondaryLocations"


def _url(company: dict, offset: int, limit: int = PAGE) -> str:
    finder = (
        f"findReqs;siteNumber={company['site_number']},"
        f"limit={limit},offset={offset},sortBy=POSTING_DATES_DESC"
    )
    return (
        f"https://{company['host']}/hcmRestApi/resources/latest/"
        f"recruitingCEJobRequisitions?onlyData=true&expand={EXPAND}&finder={finder}"
    )


def _unwrap(data: object) -> dict:
    """ORC nests the result list one level down under `items`."""
    if not isinstance(data, dict):
        raise SourceError("oracle: unexpected payload")
    items = data.get("items") or []
    if not items or not isinstance(items[0], dict):
        raise SourceError("oracle: no requisition list in payload")
    return items[0]


def probe(company: dict) -> int:
    block = _unwrap(get_json(_url(company, 0, limit=1)))
    return int(block.get("TotalJobsCount") or 0)


def fetch(company: dict) -> list[Posting]:
    host = company["host"]
    site_path = company.get("site_path", "careers")
    out: list[Posting] = []
    total = None

    for page in range(MAX_PAGES):
        block = _unwrap(get_json(_url(company, page * PAGE)))
        if total is None:
            total = int(block.get("TotalJobsCount") or 0)
        reqs = block.get("requisitionList") or []
        if not reqs:
            break
        for job in reqs:
            job_id = str(job.get("Id", ""))
            body = " ".join(
                str(job.get(k) or "")
                for k in (
                    "ShortDescriptionStr",
                    "ExternalQualificationsStr",
                    "ExternalResponsibilitiesStr",
                )
            )
            posting = Posting(
                company=company["name"],
                company_slug=company["slug"],
                industry=company["industry"],
                title=(job.get("Title") or "").strip(),
                url=(
                    f"https://{host}/hcmUI/CandidateExperience/en/sites/"
                    f"{site_path}/job/{job_id}"
                ),
                source="oracle",
                external_id=job_id,
                location=job.get("PrimaryLocation", "") or "",
                department=job.get("JobFamily", "") or job.get("Department", "") or "",
                description=clean_text(body),
                posted_at=(job.get("PostedDate") or "")[:10],
                # ORC states this outright, so no date-parsing guesswork.
                deadline=(job.get("PostingEndDate") or "")[:10],
            )
            out.append(posting)
        if total is not None and (page + 1) * PAGE >= total:
            break
    return out
