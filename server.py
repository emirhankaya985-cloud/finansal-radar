"""Finansal Radar web server (Flask + Gunicorn) for Render Free & local usage."""
from __future__ import annotations

import os
from pathlib import Path
from flask import Flask, jsonify, request, send_from_directory

from app.calendar_sync import sync_calendar_events
from app.db import Database
from app.markets import WATCHLIST, scan_markets

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"

app = Flask(__name__, static_folder=str(PUBLIC_DIR))
db = Database()


@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok", "service": "finansal-radar", "db_backend": db.backend})


@app.get("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.get("/api/markets")
def api_markets():
    market = request.args.get("market")
    rows = db.list_snapshots(market=market)
    return jsonify({"db_backend": db.backend, "count": len(rows), "items": rows, "watchlist_markets": list(WATCHLIST.keys())})


@app.post("/api/scan")
def api_scan():
    payload = request.get_json(silent=True) or {}
    markets = payload.get("markets")
    rows = scan_markets(markets=markets)
    saved = db.upsert_snapshots(rows)
    return jsonify({"status": "ok", "scanned": saved, "db_backend": db.backend})


@app.get("/api/calendar")
def api_calendar():
    events = db.list_calendar_events(limit=50)
    if not events:
        synced = sync_calendar_events()
        db.upsert_calendar_events(synced)
        events = db.list_calendar_events(limit=50)
    return jsonify({"count": len(events), "events": events})


@app.post("/api/calendar/sync")
def api_calendar_sync():
    synced = sync_calendar_events()
    saved = db.upsert_calendar_events(synced)
    return jsonify({"status": "ok", "synced": saved})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
