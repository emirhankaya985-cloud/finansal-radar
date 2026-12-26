"""Finansal Radar web server (Flask + Gunicorn) with fail-closed auth for personal calendar & mutations."""
from __future__ import annotations

import hmac
import os
from functools import wraps
from pathlib import Path
from flask import Flask, jsonify, request, send_from_directory

from app.calendar_sync import sync_calendar_events
from app.db import Database
from app.markets import WATCHLIST, scan_markets
from app.news import fetch_news_for_symbols
from app.sec_feed import fetch_sec_filings

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"

app = Flask(__name__, static_folder=str(PUBLIC_DIR))
db = Database()


def _require_api_token(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        expected = os.getenv("RADAR_API_TOKEN", "").strip()
        if not expected:
            return jsonify({"error": "auth_not_configured", "message": "RADAR_API_TOKEN must be set before accessing protected endpoints"}), 503
        auth = request.headers.get("Authorization", "")
        token = auth[7:].strip() if auth.startswith("Bearer ") else ""
        if not token or not hmac.compare_digest(token, expected):
            return jsonify({"error": "unauthorized"}), 401
        return fn(*args, **kwargs)
    return wrapper


@app.get("/healthz")
def healthz():
    return jsonify({
        "status": "ok",
        "service": "finansal-radar",
        "db_backend": db.backend,
        "auth_configured": bool(os.getenv("RADAR_API_TOKEN", "").strip()),
    })


@app.get("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.get("/api/markets")
def api_markets():
    market = request.args.get("market")
    rows = db.list_snapshots(market=market)
    return jsonify({"db_backend": db.backend, "count": len(rows), "items": rows, "watchlist_markets": list(WATCHLIST.keys())})


@app.post("/api/scan")
@_require_api_token
def api_scan():
    payload = request.get_json(silent=True) or {}
    markets = payload.get("markets")
    rows = scan_markets(markets=markets)
    saved = db.upsert_snapshots(rows)
    return jsonify({"status": "ok", "scanned": saved, "db_backend": db.backend})


@app.get("/api/calendar")
@_require_api_token
def api_calendar():
    events = db.list_calendar_events(limit=50)
    if not events:
        synced = sync_calendar_events()
        db.upsert_calendar_events(synced)
        events = db.list_calendar_events(limit=50)
    return jsonify({"count": len(events), "events": events})


@app.get("/api/news")
def api_news():
    items = db.list_news(limit=30)
    return jsonify({"count": len(items), "items": items})


@app.post("/api/calendar/sync")
@_require_api_token
def api_calendar_sync():
    synced = sync_calendar_events()
    nasdaq_syms = [s for s, _ in WATCHLIST.get("NASDAQ", [])]
    sec_events, sec_status = fetch_sec_filings(nasdaq_syms)
    synced.extend(sec_events)
    saved = db.upsert_calendar_events(synced)
    return jsonify({"status": "ok", "synced": saved, "sec_status": sec_status})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
