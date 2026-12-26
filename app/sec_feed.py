"""Guarded SEC EDGAR filings client (requires explicit SEC_USER_AGENT env var)."""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any
from urllib.request import Request, urlopen

CIK_MAP: dict[str, str] = {
    "AAPL": "0000320193",
    "MSFT": "0000789019",
    "NVDA": "0001045810",
    "AMZN": "0001018724",
    "GOOGL": "0001652044",
    "META": "0001326801",
    "TSLA": "0001318605",
    "AMD": "0000002488",
    "NFLX": "0001065280",
}


def fetch_sec_filings(symbols: list[str], forms: set[str] | None = None, timeout: int = 12) -> tuple[list[dict[str, Any]], str]:
    """Fetch recent SEC EDGAR filings. Skips cleanly if SEC_USER_AGENT is not configured."""
    user_agent = os.getenv("SEC_USER_AGENT", "").strip()
    if not user_agent or "@" not in user_agent:
        return [], "skipped_no_sec_user_agent"

    allowed = forms or {"8-K", "10-Q", "10-K"}
    events: list[dict[str, Any]] = []
    for sym in symbols:
        cik = CIK_MAP.get(sym.upper())
        if not cik:
            continue
        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        req = Request(url, headers={"User-Agent": user_agent, "Accept": "application/json"})
        try:
            with urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            recent = data.get("filings", {}).get("recent", {})
            form_list = recent.get("form", [])
            date_list = recent.get("filingDate", [])
            for form, fdate in list(zip(form_list, date_list))[:10]:
                if form not in allowed:
                    continue
                uid = hashlib.sha256(f"sec:{sym}:{form}:{fdate}".encode("utf-8")).hexdigest()[:16]
                events.append(
                    {
                        "event_id": uid,
                        "title": f"SEC {form} Filing — {sym.upper()}",
                        "event_date": str(fdate),
                        "category": "SEC_EDGAR",
                        "impact": "HIGH",
                        "source": "sec_edgar",
                    }
                )
        except Exception:
            continue
    return events, "ok"
