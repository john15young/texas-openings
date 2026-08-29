"""Lever public postings API: https://api.lever.co/v0/postings/<company>?mode=json"""

from __future__ import annotations

from ..models import Posting
from . import SourceError
from ._http import clean_text, get_json

BASE = "https://api.lever.co/v0/postings/{token}?mode=json"


def probe(token: str) -> int:
    data = get_json(BASE.format(token=token))
    if not isinstance(data, list):
        raise SourceError(f"lever: unexpected payload for {token}")
    return len(data)


def fetch(company: dict) -> list[Posting]:
    data = get_json(BASE.format(token=company["token"]))
    out: list[Posting] = []
    for job in data if isinstance(data, list) else []:
        cats = job.get("categories") or {}
        posted = job.get("createdAt")
        out.append(
            Posting(
                company=company["name"],
                company_slug=company["slug"],
                industry=company["industry"],
                title=(job.get("text") or "").strip(),
                url=job.get("hostedUrl", ""),
                source="lever",
                external_id=str(job.get("id", "")),
                location=cats.get("location", "") or "",
                department=cats.get("team", "") or cats.get("department", "") or "",
                description=clean_text(
                    (job.get("descriptionPlain") or job.get("description") or "")
                ),
                posted_at=_ms_to_date(posted),
            )
        )
    return out


def _ms_to_date(ms: object) -> str:
    from datetime import datetime, timezone

    if not isinstance(ms, (int, float)):
        return ""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).date().isoformat()
