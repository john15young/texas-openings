"""TeamWork Online (teamworkonline.com) — a sports/entertainment job board.

Unlike every other source here, this is an aggregator rather than one
company's careers site, so a single config entry yields postings from many
different organizations (teams, leagues, venues, agencies). The `company`
field on each posting comes from the listing card, not from the config.

How it works: the search form is a plain server-rendered GET, so we hit it
directly with the same query string the site's own filters produce.

    /jobs-in-sports
      ?employment_opportunity_search[query]=analytics
      &employment_opportunity_search[career_level_ids][]=98
      &page=2

Job level IDs (from the site's own filter dropdown):

    97  Intern        98  Entry Level    99  Manager
    100 Director      101 Senior         102 Part Time

Each results page holds ~100 cards with this shape:

    <div class="browse-jobs-card">
      <div class="browse-jobs-card__content">
        <div class="browse-jobs-card__content--top_row">
          <div class="browse-jobs-card__content--small">Entry Level</div>
        <a class="browse-jobs-card__content--title" href="/...-2187931">
        <div class="browse-jobs-card__content--organization">Lansing Lugnuts</div>
        <div class="browse-jobs-card__content--bottom_row">
          <div class="browse-jobs-card__content--small">Lansing, MI</div>

robots.txt allows this path (only /cdn-cgi/ is disallowed). Requests are
spaced out and capped; keep it that way, and read their Terms of Use before
pointing anything heavier at the site.
"""

from __future__ import annotations

import re
import time
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

from ..models import Posting
from . import SourceError

BASE = "https://www.teamworkonline.com"
PATH = "/jobs-in-sports"
CARD = "browse-jobs-card"
ID_RE = re.compile(r"-(\d{5,})/?$")
PAGE_DELAY = 1.5          # seconds between page requests
TIMEOUT = 30

# A stock library user-agent gets challenged by the site's CDN; identify as a
# normal browser and stay slow rather than hammering it.
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}

LEVEL_HINTS = {
    "entry level": ("entry", "full_time"),
    "intern": ("intern", "internship"),
    "part time": ("entry", "part_time"),
    "manager": ("senior", "full_time"),
    "director": ("senior", "full_time"),
    "senior": ("senior", "full_time"),
}

DEFAULT_QUERIES = [
    "analytics",
    "business intelligence",
    "data analyst",
    "strategy",
    "insights",
]
DEFAULT_LEVELS = [98]     # Entry Level
DEFAULT_MAX_PAGES = 5     # per query, ~100 cards per page


def _search_url(query: str, levels: list[int], page: int) -> str:
    params: list[tuple[str, str]] = [
        ("employment_opportunity_search[query]", query),
        ("employment_opportunity_search[sort_by]", "most_recent"),
    ]
    params += [("employment_opportunity_search[career_level_ids][]", str(v)) for v in levels]
    if page > 1:
        params.append(("page", str(page)))
    return f"{BASE}{PATH}?{urlencode(params)}"


def _get(url: str) -> str:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise SourceError(f"teamworkonline: {exc}") from exc
    return resp.text


def _text(node, selector: str) -> str:
    el = node.select_one(selector)
    return el.get_text(" ", strip=True) if el else ""


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "unknown"


def parse_page(html: str, company: dict) -> list[Posting]:
    """Parse one results page. Kept separate from fetching so it is testable."""
    soup = BeautifulSoup(html, "html.parser")
    out: list[Posting] = []

    for card in soup.select(f".{CARD}"):
        link = card.select_one(f"a.{CARD}__content--title")
        if not link or not link.get("href"):
            continue  # promo/advert cards carry no link
        href = link["href"]
        match = ID_RE.search(href)
        if not match:
            continue

        org = _text(card, f".{CARD}__content--organization") or "TeamWork Online"
        top = card.select_one(f".{CARD}__content--top_row .{CARD}__content--small")
        bottom = card.select_one(f".{CARD}__content--bottom_row .{CARD}__content--small")
        level = (top.get_text(strip=True) if top else "").lower()
        hint = LEVEL_HINTS.get(level, ("", ""))

        out.append(
            Posting(
                company=org,
                company_slug=_slug(org),
                industry=company.get("industry", "sports"),
                title=link.get_text(" ", strip=True),
                url=href if href.startswith("http") else BASE + href,
                source="teamworkonline",
                external_id=match.group(1),
                location=bottom.get_text(" ", strip=True) if bottom else "",
                department="",
                description="",  # the card has no summary; the title is what we get
                level_hint=hint[0],
                hire_type_hint=hint[1],
            )
        )
    return out


def fetch(company: dict) -> list[Posting]:
    queries = company.get("queries") or DEFAULT_QUERIES
    levels = company.get("career_levels") or DEFAULT_LEVELS
    max_pages = int(company.get("max_pages", DEFAULT_MAX_PAGES))

    seen: dict[str, Posting] = {}
    for query in queries:
        for page in range(1, max_pages + 1):
            html = _get(_search_url(query, levels, page))
            postings = parse_page(html, company)
            if not postings:
                break
            before = len(seen)
            for p in postings:
                seen.setdefault(p.external_id, p)
            # A repeated page (site clamps out-of-range pages to the last one)
            # adds nothing new - stop rather than looping to max_pages.
            if len(seen) == before:
                break
            time.sleep(PAGE_DELAY)
    return list(seen.values())


def probe(company: dict) -> int:
    """Used by scripts/validate_boards.py."""
    html = _get(_search_url("analytics", DEFAULT_LEVELS, 1))
    postings = parse_page(html, company)
    if not postings and CARD not in html:
        raise SourceError(
            "teamworkonline: no job cards found - the page markup probably "
            f"changed (expected .{CARD})"
        )
    return len(postings)
