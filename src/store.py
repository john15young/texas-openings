"""SQLite persistence.

The store is what makes the board more than a snapshot: it remembers when a
posting was first seen, keeps it visible after it disappears from the ATS
(marked closed), and powers the "newest first" sort.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone

from .models import Posting

DEFAULT_DB = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "data", "openings.db"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS postings (
    key            TEXT PRIMARY KEY,
    company        TEXT NOT NULL,
    company_slug   TEXT NOT NULL,
    feed           TEXT,
    industry       TEXT NOT NULL,
    title          TEXT NOT NULL,
    url            TEXT NOT NULL,
    source         TEXT NOT NULL,
    external_id    TEXT,
    location       TEXT,
    location_bucket TEXT,
    location_tier  TEXT,
    start_timing   TEXT,
    department     TEXT,
    posted_at      TEXT,
    role_family    TEXT,
    seniority      TEXT,
    hire_type      TEXT,
    in_scope       INTEGER,
    confidence     TEXT,
    deadline       TEXT,
    scope_reason   TEXT,
    classified_by  TEXT,
    first_seen     TEXT NOT NULL,
    last_seen      TEXT NOT NULL,
    status         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scope ON postings (in_scope, status);
CREATE INDEX IF NOT EXISTS idx_company ON postings (company_slug);
CREATE INDEX IF NOT EXISTS idx_feed ON postings (feed);

CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT,
    finished_at  TEXT,
    scanned      INTEGER,
    kept         INTEGER,
    companies_ok INTEGER,
    companies_failed INTEGER,
    notes        TEXT,
    health       TEXT          -- JSON: per-source outcome for this run
);
"""

FIELDS = [
    "key", "company", "company_slug", "feed", "industry", "title", "url", "source",
    "external_id", "location", "location_bucket", "location_tier",
    "start_timing", "department", "posted_at",
    "role_family", "seniority", "hire_type", "in_scope", "confidence",
    "deadline", "scope_reason", "classified_by", "first_seen", "last_seen",
    "status",
]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(path: str = DEFAULT_DB) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    """Bring a database created by an older version up to date."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(postings)")}
    if "feed" not in cols:
        conn.execute("ALTER TABLE postings ADD COLUMN feed TEXT")
        conn.execute("UPDATE postings SET feed = company_slug WHERE feed IS NULL")
    for col, default in (
        ("location_tier", "outside"),
        ("start_timing", "now"),
        ("confidence", "confident"),
        ("deadline", ""),
    ):
        if col not in cols:
            conn.execute(f"ALTER TABLE postings ADD COLUMN {col} TEXT")
            conn.execute(f"UPDATE postings SET {col} = ? WHERE {col} IS NULL", (default,))
    run_cols = {r["name"] for r in conn.execute("PRAGMA table_info(runs)")}
    if "health" not in run_cols:
        conn.execute("ALTER TABLE runs ADD COLUMN health TEXT")
    conn.commit()


def upsert(conn: sqlite3.Connection, postings: list[Posting]) -> tuple[int, int]:
    """Insert new postings, refresh existing ones. Returns (new, updated)."""
    now = _now()
    new = updated = 0
    for p in postings:
        row = conn.execute(
            "SELECT first_seen FROM postings WHERE key = ?", (p.key,)
        ).fetchone()
        d = p.to_dict()
        d["in_scope"] = int(p.in_scope)
        d["last_seen"] = now
        d["status"] = "open"
        if row:
            d["first_seen"] = row["first_seen"]
            updated += 1
        else:
            d["first_seen"] = now
            new += 1
        conn.execute(
            f"INSERT OR REPLACE INTO postings ({','.join(FIELDS)}) "
            f"VALUES ({','.join('?' for _ in FIELDS)})",
            [d[f] for f in FIELDS],
        )
    conn.commit()
    return new, updated


def close_missing(
    conn: sqlite3.Connection, seen_feeds: list[str], run_started: str
) -> int:
    """Mark postings that vanished from a feed we scraped successfully.

    Keyed on `feed` (the config entry), not company: a feed that failed this
    run must not have its postings marked closed, and an aggregator feed
    covers many companies at once.
    """
    if not seen_feeds:
        return 0
    marks = ",".join("?" for _ in seen_feeds)
    cur = conn.execute(
        f"UPDATE postings SET status = 'closed' "
        f"WHERE status = 'open' AND last_seen < ? AND feed IN ({marks})",
        [run_started, *seen_feeds],
    )
    conn.commit()
    return cur.rowcount


def purge_closed(conn: sqlite3.Connection, days: int = 45) -> int:
    """Drop postings that have been closed longer than `days`."""
    cur = conn.execute(
        "DELETE FROM postings WHERE status = 'closed' "
        "AND julianday('now') - julianday(last_seen) > ?",
        (days,),
    )
    conn.commit()
    return cur.rowcount


def in_scope_rows(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM postings WHERE in_scope = 1 "
        "ORDER BY first_seen DESC, company, title"
    ).fetchall()
    return [dict(r) for r in rows]


def record_run(conn: sqlite3.Connection, **kwargs) -> None:
    conn.execute(
        "INSERT INTO runs (started_at, finished_at, scanned, kept, "
        "companies_ok, companies_failed, notes, health) VALUES (?,?,?,?,?,?,?,?)",
        (
            kwargs.get("started_at"),
            _now(),
            kwargs.get("scanned", 0),
            kwargs.get("kept", 0),
            kwargs.get("companies_ok", 0),
            kwargs.get("companies_failed", 0),
            kwargs.get("notes", ""),
            json.dumps(kwargs.get("health", []), separators=(",", ":")),
        ),
    )
    conn.commit()


def last_run(conn: sqlite3.Connection) -> dict | None:
    row = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None
