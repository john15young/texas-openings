"""Web server for the board.

Serves the rendered page and exposes a token-protected /refresh endpoint.

On a free Render instance there is no cron and no persistent disk, so the
refresh strategy is: scrape once shortly after boot (in a background thread,
so the health check passes immediately), and skip it if the database already
has a recent run. A free instance sleeps when idle and boots again on the next
visit, which means the board refreshes roughly whenever you come back to it.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timedelta, timezone

from flask import Flask, abort, jsonify, request, send_from_directory

from src import store
from src.pipeline import run
from src.render_site import PUBLIC, render

app = Flask(__name__, static_folder=None)
_lock = threading.Lock()

DB_PATH = os.environ.get("OPENINGS_DB", store.DEFAULT_DB)
REFRESH_TOKEN = os.environ.get("REFRESH_TOKEN", "")
REFRESH_ON_BOOT = os.environ.get("REFRESH_ON_BOOT", "true").lower() == "true"
MIN_HOURS_BETWEEN_BOOT_REFRESHES = float(os.environ.get("REFRESH_MIN_HOURS", "6"))


def _hours_since_last_run() -> float | None:
    try:
        conn = store.connect(DB_PATH)
        last = store.last_run(conn)
        conn.close()
    except Exception:  # noqa: BLE001 - never let this stop the server booting
        return None
    if not last or not last.get("finished_at"):
        return None
    try:
        then = datetime.fromisoformat(last["finished_at"])
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then) / timedelta(hours=1)


def _refresh(reason: str) -> dict | None:
    """Run the pipeline once. Returns None if another run holds the lock."""
    if not _lock.acquire(blocking=False):
        return None
    try:
        print(f"[refresh] starting ({reason})")
        summary = run(db_path=DB_PATH)
        render(db_path=DB_PATH)
        print(f"[refresh] done: {summary['kept']} roles in scope")
        return summary
    except Exception as exc:  # noqa: BLE001
        print(f"[refresh] failed: {type(exc).__name__}: {exc}")
        return {"error": str(exc)}
    finally:
        _lock.release()


def _maybe_refresh_on_boot() -> None:
    if not REFRESH_ON_BOOT:
        return
    age = _hours_since_last_run()
    if age is not None and age < MIN_HOURS_BETWEEN_BOOT_REFRESHES:
        print(f"[boot] last refresh was {age:.1f}h ago, skipping")
        return
    threading.Thread(
        target=_refresh, args=("boot",), name="boot-refresh", daemon=True
    ).start()


@app.route("/")
def index():
    path = os.path.join(PUBLIC, "index.html")
    if not os.path.exists(path):
        # No scrape has finished yet - render whatever the database has so the
        # page is a working (if empty) board rather than a 404.
        render(db_path=DB_PATH)
    return send_from_directory(PUBLIC, "index.html")


@app.route("/data.json")
def data():
    return send_from_directory(PUBLIC, "data.json")


@app.route("/healthz")
def healthz():
    conn = store.connect(DB_PATH)
    last = store.last_run(conn)
    conn.close()
    return jsonify(
        {
            "ok": True,
            "refreshing": _lock.locked(),
            "hours_since_last_run": _hours_since_last_run(),
            "last_run": last,
        }
    )


@app.route("/refresh", methods=["POST"])
def refresh():
    if not REFRESH_TOKEN or request.headers.get("X-Refresh-Token") != REFRESH_TOKEN:
        abort(403)
    summary = _refresh("manual")
    if summary is None:
        return jsonify({"status": "a refresh is already running"}), 409
    return jsonify(summary)


_maybe_refresh_on_boot()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
