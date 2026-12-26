"""Finansal Radar web server (Flask + Gunicorn) — fully password-protected with signed HTTP-only cookies."""
from __future__ import annotations

import hashlib
import hmac
import os
from functools import wraps
from pathlib import Path
from flask import Flask, jsonify, make_response, request, send_from_directory

from app.calendar_sync import sync_calendar_events
from app.db import Database
from app.markets import WATCHLIST, scan_markets
from app.news import fetch_news_for_symbols
from app.notifications import dispatch_high_impact_events, evaluate_price_alerts, send_ntfy_message, send_telegram_message
from app.report_engine import build_master_report
from app.sec_feed import fetch_sec_filings
from app.watchlist import parse_tradingview_entry

BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "public"
REPORTS_DIR = BASE_DIR / "data" / "reports"
SESSION_COOKIE = "fr_session"

app = Flask(__name__, static_folder=str(PUBLIC_DIR))
db = Database()
db.seed_watchlist_if_empty(WATCHLIST)


def _active_secret() -> str:
    return (os.getenv("RADAR_PASSWORD") or os.getenv("RADAR_API_TOKEN") or "").strip()


def _sign_session(secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), b"finansal-radar-session-v1", hashlib.sha256).hexdigest()


def _is_authenticated() -> tuple[bool, int]:
    secret = _active_secret()
    if not secret:
        return False, 503
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:].strip()
        if token and hmac.compare_digest(token, secret):
            return True, 200
    cookie_val = request.cookies.get(SESSION_COOKIE, "")
    if cookie_val and hmac.compare_digest(cookie_val, _sign_session(secret)):
        return True, 200
    return False, 401


def _require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        ok, code = _is_authenticated()
        if not ok:
            msg = "RADAR_API_TOKEN or RADAR_PASSWORD not configured" if code == 503 else "unauthorized"
            return jsonify({"error": msg}), code
        return fn(*args, **kwargs)
    return wrapper


def _db_watchlist_grouped() -> dict[str, list[tuple[str, str]]]:
    rows = db.list_watchlist()
    if not rows:
        return WATCHLIST
    grouped: dict[str, list[tuple[str, str]]] = {"BIST": [], "NASDAQ": [], "CRYPTO": []}
    for r in rows:
        m = r["market"].upper()
        grouped.setdefault(m, []).append((r["symbol"], r["name"]))
    return grouped


@app.get("/healthz")
def healthz():
    return jsonify({
        "status": "ok",
        "service": "finansal-radar",
        "db_backend": db.backend,
        "auth_configured": bool(_active_secret()),
    })


@app.get("/")
def index():
    return send_from_directory(PUBLIC_DIR, "index.html")


@app.get("/api/auth/status")
def auth_status():
    ok, _ = _is_authenticated()
    return jsonify({
        "authenticated": ok,
        "auth_configured": bool(_active_secret()),
        "db_backend": db.backend,
        "integrations": {
            "telegram": bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID")),
            "ntfy": bool(os.getenv("NTFY_TOPIC")),
            "calendar_ics": bool(os.getenv("CALENDAR_ICS_URL")),
            "sec_edgar": bool(os.getenv("SEC_USER_AGENT")),
        },
    })


@app.post("/api/login")
def api_login():
    secret = _active_secret()
    if not secret:
        return jsonify({"error": "auth_not_configured"}), 503
    payload = request.get_json(silent=True) or {}
    password = str(payload.get("password", "")).strip()
    if not password or not hmac.compare_digest(password, secret):
        return jsonify({"error": "invalid_password"}), 401
    resp = make_response(jsonify({"status": "ok", "authenticated": True}))
    resp.set_cookie(
        SESSION_COOKIE,
        _sign_session(secret),
        httponly=True,
        samesite="Lax",
        secure=request.is_secure,
        max_age=60 * 60 * 24 * 14,
    )
    return resp


@app.post("/api/logout")
def api_logout():
    resp = make_response(jsonify({"status": "ok", "authenticated": False}))
    resp.delete_cookie(SESSION_COOKIE)
    return resp


@app.get("/api/markets")
@_require_auth
def api_markets():
    market = request.args.get("market")
    rows = db.list_snapshots(market=market)
    return jsonify({"db_backend": db.backend, "count": len(rows), "items": rows})


@app.get("/api/live-prices")
@_require_auth
def api_live_prices():
    """Fast live price refresh (Yahoo Finance intraday/latest) for currently tracked symbols."""
    import yfinance as yf
    from datetime import datetime, timezone

    rows = db.list_snapshots()
    if not rows:
        return jsonify({"updated": 0, "items": []})
    syms = [r["symbol"] for r in rows]
    now = datetime.now(timezone.utc).isoformat()
    updated_rows = []
    try:
        data = yf.download(syms, period="2d", interval="1d", group_by="ticker", progress=False, threads=True)
        for r in rows:
            sym = r["symbol"]
            try:
                df = data[sym] if len(syms) > 1 else data
                closes = df["Close"].dropna().tolist()
                if closes:
                    price = round(float(closes[-1]), 4)
                    prev = float(closes[-2]) if len(closes) >= 2 else price
                    chg = round(((price - prev) / prev * 100.0) if prev else 0.0, 2)
                    r["price"] = price
                    r["change_pct"] = chg
                    r["updated_at"] = now
                    updated_rows.append(r)
            except Exception:
                continue
    except Exception:
        pass
    if updated_rows:
        db.upsert_snapshots(updated_rows)
    return jsonify({"updated": len(updated_rows), "updated_at": now, "items": db.list_snapshots()})


@app.post("/api/scan")
@_require_auth
def api_scan():
    payload = request.get_json(silent=True) or {}
    markets = payload.get("markets")
    grouped = _db_watchlist_grouped()
    rows = scan_markets(markets=markets, custom_watchlist=grouped)
    saved = db.upsert_snapshots(rows)
    syms = [s for m in grouped.values() for s, _ in m][:12]
    news_items, cb = fetch_news_for_symbols(syms)
    news_saved = db.upsert_news(news_items)
    return jsonify({"status": "ok", "scanned": saved, "news_saved": news_saved, "circuit_breaker": cb, "db_backend": db.backend})


@app.post("/api/scan-one")
@_require_auth
def api_scan_one():
    payload = request.get_json(silent=True) or {}
    raw = str(payload.get("symbol", "")).strip()
    name = str(payload.get("name", "")).strip()
    market_override = str(payload.get("market", "")).strip().upper()
    parsed = parse_tradingview_entry(raw)
    if not parsed:
        return jsonify({"error": "invalid_symbol"}), 400
    market, symbol = parsed
    if market_override in {"BIST", "NASDAQ", "CRYPTO", "COMMODITY"}:
        market = market_override
        if market == "BIST" and not symbol.endswith(".IS"):
            symbol = f"{symbol}.IS"
        if market == "CRYPTO" and not symbol.endswith("-USD"):
            symbol = f"{symbol}-USD"
    rows = scan_markets(custom_watchlist={market: [(symbol, name or symbol)]})
    if not rows:
        return jsonify({"error": "symbol_not_found_on_yahoo", "symbol": symbol}), 404
    db.add_watchlist_item(symbol, market, name or symbol)
    db.upsert_snapshots(rows)
    return jsonify({"status": "ok", "item": rows[0]})


@app.get("/api/watchlist")
@_require_auth
def api_watchlist_list():
    return jsonify({"items": db.list_watchlist()})


@app.post("/api/watchlist")
@_require_auth
def api_watchlist_add():
    payload = request.get_json(silent=True) or {}
    raw = str(payload.get("symbol", "")).strip()
    name = str(payload.get("name", "")).strip()
    market_override = str(payload.get("market", "")).strip().upper()
    parsed = parse_tradingview_entry(raw)
    if not parsed:
        return jsonify({"error": "invalid_symbol"}), 400
    market, symbol = parsed
    if market_override in {"BIST", "NASDAQ", "CRYPTO", "COMMODITY"}:
        market = market_override
        if market == "BIST" and not symbol.endswith(".IS"):
            symbol = f"{symbol}.IS"
        if market == "CRYPTO" and not symbol.endswith("-USD"):
            symbol = f"{symbol}-USD"
    db.add_watchlist_item(symbol, market, name or symbol)
    return jsonify({"status": "ok", "symbol": symbol, "market": market})


@app.delete("/api/watchlist/<path:symbol>")
@_require_auth
def api_watchlist_delete(symbol: str):
    deleted = db.remove_watchlist_item(symbol)
    return jsonify({"status": "ok", "deleted": deleted, "symbol": symbol})


@app.get("/api/sources")
@_require_auth
def api_sources_list():
    return jsonify({"items": db.list_sources()})


@app.post("/api/sources")
@_require_auth
def api_sources_add():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    url = str(payload.get("url", "")).strip()
    category = str(payload.get("category", "FINANS")).strip()
    if not name or not url.startswith(("http://", "https://")):
        return jsonify({"error": "invalid_source"}), 400
    sid = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    db.add_source(sid, name, url, category)
    return jsonify({"status": "ok", "source_id": sid})


@app.delete("/api/sources/<source_id>")
@_require_auth
def api_sources_delete(source_id: str):
    deleted = db.remove_source(source_id)
    return jsonify({"status": "ok", "deleted": deleted})


@app.get("/api/news")
@_require_auth
def api_news():
    items = db.list_news(limit=30)
    return jsonify({"count": len(items), "items": items})


@app.get("/api/calendar")
@_require_auth
def api_calendar():
    events = db.list_calendar_events(limit=50)
    if not events:
        synced = sync_calendar_events()
        db.upsert_calendar_events(synced)
        events = db.list_calendar_events(limit=50)
    return jsonify({"count": len(events), "events": events})


@app.post("/api/calendar/sync")
@_require_auth
def api_calendar_sync():
    synced = sync_calendar_events()
    grouped = _db_watchlist_grouped()
    nasdaq_syms = [s for s, _ in grouped.get("NASDAQ", [])]
    sec_events, sec_status = fetch_sec_filings(nasdaq_syms)
    synced.extend(sec_events)
    saved = db.upsert_calendar_events(synced)
    notif = dispatch_high_impact_events(synced, db)
    return jsonify({"status": "ok", "synced": saved, "sec_status": sec_status, "notifications": notif})


@app.post("/api/notify/test")
@_require_auth
def api_notify_test():
    tg_ok, tg_msg = send_telegram_message("Finansal Radar: Telegram bildirim testi basarili.")
    ntfy_ok, ntfy_msg = send_ntfy_message("Finansal Radar Test", "ntfy bildirim testi basarili.")
    return jsonify({"telegram": {"ok": tg_ok, "status": tg_msg}, "ntfy": {"ok": ntfy_ok, "status": ntfy_msg}})


@app.get("/api/reports")
@_require_auth
def api_reports_list():
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for p in sorted(REPORTS_DIR.glob("*.pdf")):
        items.append({
            "filename": p.name,
            "title": p.stem.replace("-", " ").title(),
            "size_kb": round(p.stat().st_size / 1024, 1),
            "url": f"/api/reports/{p.name}",
        })
    return jsonify({"count": len(items), "items": items})


@app.get("/api/reports/live-master")
@_require_auth
def api_live_master_report():
    snapshots = db.list_snapshots()
    events = db.list_calendar_events(limit=15)
    return jsonify(build_master_report(snapshots, events))


@app.get("/api/reports/<path:filename>")
@_require_auth
def api_reports_file(filename: str):
    if "/" in filename or "\\" in filename or not filename.lower().endswith(".pdf"):
        return jsonify({"error": "invalid_filename"}), 400
    return send_from_directory(REPORTS_DIR, filename, mimetype="application/pdf")


@app.get("/api/alerts")
@_require_auth
def api_alerts_list():
    return jsonify({"items": db.list_alerts()})


@app.post("/api/alerts")
@_require_auth
def api_alerts_add():
    payload = request.get_json(silent=True) or {}
    raw = str(payload.get("symbol", "")).strip()
    market_override = str(payload.get("market", "")).strip().upper()
    direction = str(payload.get("direction", "ABOVE")).strip().upper()
    note = str(payload.get("note", "")).strip()
    try:
        target_price = float(payload.get("target_price"))
    except (TypeError, ValueError):
        return jsonify({"error": "invalid_target_price"}), 400
    parsed = parse_tradingview_entry(raw)
    if not parsed or target_price <= 0:
        return jsonify({"error": "invalid_alert"}), 400
    market, symbol = parsed
    if market_override in {"BIST", "NASDAQ", "CRYPTO", "COMMODITY"}:
        market = market_override
        if market == "BIST" and not symbol.endswith(".IS"):
            symbol = f"{symbol}.IS"
        if market == "CRYPTO" and not symbol.endswith("-USD"):
            symbol = f"{symbol}-USD"
    aid = db.add_alert(symbol, market, target_price, direction, note)
    return jsonify({"status": "ok", "id": aid, "symbol": symbol, "target_price": target_price})


@app.delete("/api/alerts/<int:alert_id>")
@_require_auth
def api_alerts_delete(alert_id: int):
    deleted = db.remove_alert(alert_id)
    return jsonify({"status": "ok", "deleted": deleted})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
