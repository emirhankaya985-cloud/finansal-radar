"""Live macroeconomic calendar feed (US/TR/EU/UK, FED/ECB/TCMB) with safe fallback."""
from __future__ import annotations

import hashlib
import json
from typing import Any
from urllib.request import Request, urlopen

FF_THIS_WEEK_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
TRACKED_COUNTRIES = {"USD", "EUR", "GBP", "TRY"}


def parse_ff_calendar(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for item in raw_items:
        country = str(item.get("country", "")).upper().strip()
        impact = str(item.get("impact", "")).upper().strip()
        title = str(item.get("title", "")).strip()
        date_raw = str(item.get("date", "")).strip()
        if country not in TRACKED_COUNTRIES or not title or not date_raw:
            continue
        if impact not in {"HIGH", "MEDIUM"}:
            continue
        event_date = date_raw[:10]
        uid = hashlib.sha256(f"macro:{country}:{event_date}:{title}".encode("utf-8")).hexdigest()[:16]
        events.append(
            {
                "event_id": uid,
                "title": f"[{country}] {title}",
                "event_date": event_date,
                "category": f"MACRO_{country}",
                "impact": impact,
                "source": "forexfactory_json",
            }
        )
    return events


def fetch_macro_calendar(timeout: int = 12) -> tuple[list[dict[str, Any]], str]:
    req = Request(FF_THIS_WEEK_URL, headers={"User-Agent": "FinansalRadar/1.0"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(payload, list):
            return parse_ff_calendar(payload), "ok"
        return [], "invalid_payload"
    except Exception:
        return [], "fallback_offline"
