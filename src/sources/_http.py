"""Shared HTTP helpers: polite headers, retries, and HTML stripping."""

from __future__ import annotations

import html
import re
import time
from typing import Any

import requests

from . import SourceError

USER_AGENT = (
    "openings-board/1.0 (personal job aggregator; contact via the site footer)"
)
TIMEOUT = 30
MAX_DESC = 6000


def _request(method: str, url: str, **kwargs: Any) -> requests.Response:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    headers.update(kwargs.pop("headers", {}))
    last: Exception | None = None
    for attempt in range(3):
        try:
            resp = requests.request(
                method, url, headers=headers, timeout=TIMEOUT, **kwargs
            )
            if resp.status_code == 429 or resp.status_code >= 500:
                time.sleep(2 ** attempt)
                last = SourceError(f"{resp.status_code} from {url}")
                continue
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:  # network, timeout, 4xx
            last = exc
            if isinstance(exc, requests.HTTPError) and exc.response is not None:
                if 400 <= exc.response.status_code < 500:
                    raise SourceError(f"{exc.response.status_code} from {url}") from exc
            time.sleep(2 ** attempt)
    raise SourceError(f"failed to fetch {url}: {last}")


def get_json(url: str, **kwargs: Any) -> Any:
    resp = _request("GET", url, **kwargs)
    try:
        return resp.json()
    except ValueError as exc:
        raise SourceError(f"non-JSON response from {url}") from exc


def post_json(url: str, payload: dict, **kwargs: Any) -> Any:
    resp = _request(
        "POST",
        url,
        json=payload,
        headers={"Content-Type": "application/json"},
        **kwargs,
    )
    try:
        return resp.json()
    except ValueError as exc:
        raise SourceError(f"non-JSON response from {url}") from exc


_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def clean_text(raw: str | None) -> str:
    """Strip HTML tags and collapse whitespace, then truncate."""
    if not raw:
        return ""
    text = html.unescape(_TAG.sub(" ", raw))
    text = _WS.sub(" ", html.unescape(text)).strip()
    return text[:MAX_DESC]
