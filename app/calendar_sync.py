"""Calendar integration: Google Calendar ICS feed + custom market calendar events."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.request import urlopen

CUSTOM_EVENTS_PATH = Path(__file__).resolve().parents[1] / "data" / "custom_events.json"


def parse_ics_events(ics_text: str, source: str = "google_calendar") -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    blocks = re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", ics_text, flags=re.S)
    for block in blocks:
        summary_m = re.search(r"SUMMARY(?:;[^:]*)?:([^\r\n]+)", block)
        dtstart_m = re.search(r"DTSTART(?:;[^:]*)?:([^\r\n]+)", block)
        if not summary_m or not dtstart_m:
            continue
        title = summary_m.group(1).strip()
        raw_dt = dtstart_m.group(1).strip()
        date_str = f"{raw_dt[0:4]}-{raw_dt[4:6]}-{raw_dt[6:8]}" if len(raw_dt) >= 8 and raw_dt[:8].isdigit() else raw_dt
        uid = hashlib.sha256(f"{source}:{date_str}:{title}".encode("utf-8")).hexdigest()[:16]
        events.append(
            {
                "event_id": uid,
                "title": title,
                "event_date": date_str,
                "category": "PERSONAL_CALENDAR",
                "impact": "MEDIUM",
                "source": source,
            }
        )
    return events


def load_custom_events(path: Path | None = None) -> list[dict[str, Any]]:
    target = path or CUSTOM_EVENTS_PATH
    if not target.exists():
        return []
    raw = json.loads(target.read_text(encoding="utf-8"))
    out: list[dict[str, Any]] = []
    for item in raw:
        title = str(item.get("title", "")).strip()
        date_str = str(item.get("date", "")).strip()
        if not title or not date_str:
            continue
        uid = hashlib.sha256(f"custom:{date_str}:{title}".encode("utf-8")).hexdigest()[:16]
        out.append(
            {
                "event_id": uid,
                "title": title,
                "event_date": date_str,
                "category": str(item.get("category", "MACRO")),
                "impact": str(item.get("impact", "HIGH")),
                "source": "market_calendar",
            }
        )
    return out


def sync_calendar_events(ics_url: str | None = None, include_macro: bool = True) -> list[dict[str, Any]]:
    events = load_custom_events()
    if include_macro:
        from app.economic import fetch_macro_calendar
        macro_events, _ = fetch_macro_calendar()
        events.extend(macro_events)
    url = (ics_url if ics_url is not None else os.getenv("CALENDAR_ICS_URL", "")).strip()
    if url.startswith(("http://", "https://")):
        try:
            with urlopen(url, timeout=15) as resp:
                ics_text = resp.read().decode("utf-8", errors="replace")
            events.extend(parse_ics_events(ics_text, source="google_calendar"))
        except Exception:
            pass
    return events
