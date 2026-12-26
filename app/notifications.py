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
