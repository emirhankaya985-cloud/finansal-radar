"""Unified Telegram + ntfy.sh notification dispatcher (idempotent, never logs secrets)."""
from __future__ import annotations

import json
import os
from typing import Any
from urllib.request import Request, urlopen


def send_telegram_message(text: str, timeout: int = 10) -> tuple[bool, str]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False, "skipped_no_telegram_config"
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=timeout) as resp:
            return (200 <= resp.status < 300), "ok"
    except Exception:
        return False, "telegram_error"


def send_ntfy_message(title: str, text: str, priority: str = "high", timeout: int = 10) -> tuple[bool, str]:
    topic = os.getenv("NTFY_TOPIC", "").strip()
    if not topic:
        return False, "skipped_no_ntfy_topic"
    req = Request(
        f"https://ntfy.sh/{topic}",
        data=text.encode("utf-8"),
        headers={"Title": title, "Priority": priority},
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            return (200 <= resp.status < 300), "ok"
    except Exception:
        return False, "ntfy_error"


def dispatch_high_impact_events(events: list[dict[str, Any]], db: Any) -> dict[str, Any]:
    sent_tg = 0
    sent_ntfy = 0
    for ev in events:
        if str(ev.get("impact", "")).upper() != "HIGH":
            continue
        notif_id = f"ev:{ev['event_id']}"
        if db.has_notification(notif_id):
            continue
        msg = f"[Finansal Radar HIGH]\n{ev['event_date']} | {ev['category']}\n{ev['title']}"
        tg_ok, _ = send_telegram_message(msg)
        ntfy_ok, _ = send_ntfy_message("Finansal Radar [HIGH]", msg)
        if tg_ok:
            sent_tg += 1
        if ntfy_ok:
            sent_ntfy += 1
        if tg_ok or ntfy_ok:
            db.mark_notification_sent(notif_id)
    return {"telegram_sent": sent_tg, "ntfy_sent": sent_ntfy}


def evaluate_price_alerts(snapshots: list[dict[str, Any]], db: Any) -> dict[str, int]:
    """Check user price alerts against latest snapshots and send idempotent Telegram+ntfy alerts."""
    price_map = {str(s["symbol"]).upper(): float(s["price"]) for s in snapshots}
    triggered = 0
    for al in db.list_alerts():
        sym = str(al["symbol"]).upper()
        if sym not in price_map:
            continue
        price = price_map[sym]
        target = float(al["target_price"])
        direction = str(al["direction"]).upper()
        hit = (direction == "ABOVE" and price >= target) or (direction == "BELOW" and price <= target)
        if not hit:
            continue
        notif_id = f"alert:{al['id']}"
        if db.has_notification(notif_id):
            continue
        arrow = "USTUNE CIKTI" if direction == "ABOVE" else "ALTINA INDI"
        msg = f"[Finansal Radar FIYAT ALARMI]\n{sym} ({al['market']}): {price}\nHedef ({target}) {arrow}\n{al.get('note') or ''}".strip()
        tg_ok, _ = send_telegram_message(msg)
        ntfy_ok, _ = send_ntfy_message(f"Fiyat Alarmi: {sym}", msg)
        if tg_ok or ntfy_ok:
            db.mark_notification_sent(notif_id)
            triggered += 1
    return {"alerts_triggered": triggered}


def evaluate_mover_alerts(snapshots: list[dict[str, Any]], db: Any, threshold_pct: float = 2.0) -> dict[str, int]:
    """Send idempotent daily Telegram+ntfy alerts for any asset (incl. Gold/Silver/Copper/Oil) moving >= +/-threshold_pct."""
    from datetime import datetime, timezone

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    sent = 0
    for s in snapshots:
        chg = float(s.get("change_pct") or 0.0)
        if abs(chg) < threshold_pct:
            continue
        direction = "UP" if chg > 0 else "DOWN"
        sym = str(s["symbol"]).upper()
        notif_id = f"mover:{sym}:{today}:{direction}"
        if db.has_notification(notif_id):
            continue
        arrow = "YUKSELIS" if chg > 0 else "DUSUS"
        msg = f"[Finansal Radar {arrow} {chg:+.2f}%]\n{sym} ({s.get('name', '')} · {s.get('market', '')})\nFiyat: {s.get('price')} | Skor: {s.get('score')}/100"
        tg_ok, _ = send_telegram_message(msg)
        ntfy_ok, _ = send_ntfy_message(f"{sym} {chg:+.2f}%", msg)
        if tg_ok or ntfy_ok:
            db.mark_notification_sent(notif_id)
            sent += 1
    return {"movers_sent": sent}


def dispatch_macro_reminders(events: list[dict[str, Any]], db: Any) -> dict[str, int]:
    """Send 1-day advance reminders for Tier-2 (MEDIUM) and Tier-3 (HIGH) macro calendar events (inflation, rates, etc.)."""
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc).date()
    window = {now.isoformat(), (now + timedelta(days=1)).isoformat()}
    sent = 0
    for ev in events:
        impact = str(ev.get("impact", "")).upper()
        if impact not in {"HIGH", "MEDIUM"}:
            continue
        ev_date = str(ev.get("event_date", ""))[:10]
        if ev_date not in window:
            continue
        notif_id = f"macro_rem:{ev['event_id']}:{ev_date}"
        if db.has_notification(notif_id):
            continue
        tier = "3. KADEME (HIGH)" if impact == "HIGH" else "2. KADEME (MEDIUM)"
        when = "BUGUN" if ev_date == now.isoformat() else "YARIN (ONCEDEN HATIRLATMA)"
        msg = f"[Finansal Radar TAKVIM · {tier}]\n{when} ({ev_date})\n{ev.get('category', '')}: {ev.get('title', '')}"
        tg_ok, _ = send_telegram_message(msg)
        ntfy_ok, _ = send_ntfy_message(f"Takvim {when}", msg)
        if tg_ok or ntfy_ok:
            db.mark_notification_sent(notif_id)
            sent += 1
    return {"macro_reminders_sent": sent}


def dispatch_breaking_news(news_items: list[dict[str, Any]], db: Any, max_per_run: int = 3) -> dict[str, int]:
    """Send idempotent Telegram+ntfy alerts for newly discovered stock/commodity news (bounded to avoid spam)."""
    sent = 0
    for n in news_items:
        if sent >= max_per_run:
            break
        notif_id = f"news:{n['news_id']}"
        if db.has_notification(notif_id):
            continue
        msg = f"[Finansal Radar HABER · {n.get('symbol', '')}]\n{n.get('title', '')}\n{n.get('url', '')}"
        tg_ok, _ = send_telegram_message(msg)
        ntfy_ok, _ = send_ntfy_message(f"Haber: {n.get('symbol', '')}", msg, priority="default")
        if tg_ok or ntfy_ok:
            db.mark_notification_sent(notif_id)
            sent += 1
    return {"news_alerts_sent": sent}
