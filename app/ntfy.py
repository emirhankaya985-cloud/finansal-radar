"""Idempotent ntfy.sh mobile notifications (HIGH-impact only, never logs topic secret)."""
from __future__ import annotations

import os
from typing import Any
from urllib.request import Request, urlopen


def send_high_impact_alerts(events: list[dict[str, Any]], db: Any, timeout: int = 10) -> dict[str, int | str]:
    topic = os.getenv("NTFY_TOPIC", "").strip()
    if not topic:
        return {"status": "skipped_no_topic", "sent": 0}

    sent = 0
    for ev in events:
        if str(ev.get("impact", "")).upper() != "HIGH":
            continue
        notif_id = f"ev:{ev['event_id']}"
        if db.has_notification(notif_id):
            continue
        body = f"{ev['event_date']} | {ev['category']} | {ev['title']}".encode("utf-8")
        req = Request(
            f"https://ntfy.sh/{topic}",
            data=body,
            headers={"Title": "Finansal Radar [HIGH]", "Priority": "high"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=timeout) as resp:
                if 200 <= resp.status < 300:
                    db.mark_notification_sent(notif_id)
                    sent += 1
        except Exception:
            continue
    return {"status": "ok", "sent": sent}
