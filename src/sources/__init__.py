"""ATS source registry.

Every source module exposes:

    fetch(company: dict) -> list[Posting]

`company` is one entry from config/companies.yaml. Sources raise
`SourceError` on a hard failure so the pipeline can keep going with the
rest of the company list.
"""

from __future__ import annotations


class SourceError(RuntimeError):
    """Raised when a board cannot be fetched or parsed."""


from . import (  # noqa: E402
    ashby,
    greenhouse,
    lever,
    oracle,
    smartrecruiters,
    teamworkonline,
    workday,
)

REGISTRY = {
    "greenhouse": greenhouse.fetch,
    "lever": lever.fetch,
    "ashby": ashby.fetch,
    "smartrecruiters": smartrecruiters.fetch,
    "workday": workday.fetch,
    "oracle": oracle.fetch,
    "teamworkonline": teamworkonline.fetch,
}

PROBES = {
    "greenhouse": greenhouse.probe,
    "lever": lever.probe,
    "ashby": ashby.probe,
    "smartrecruiters": smartrecruiters.probe,
    "workday": workday.probe,
    "oracle": oracle.probe,
    "teamworkonline": teamworkonline.probe,
}

# Sources whose probe() needs the whole config entry rather than a token,
# because there is no single slug that identifies the board.
PROBE_TAKES_COMPANY = {"workday", "oracle", "teamworkonline"}

# Sources where one config entry returns postings from many organizations.
AGGREGATORS = {"teamworkonline"}

__all__ = ["REGISTRY", "PROBES", "PROBE_TAKES_COMPANY", "AGGREGATORS", "SourceError"]
