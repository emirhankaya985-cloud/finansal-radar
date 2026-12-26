"""Google News RSS feed fetcher with 429/503 circuit breaker for BIST, NASDAQ, and Crypto."""
from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote_plus
from urllib.request import Request, urlopen


def parse_google_news_rss(xml_text: str, symbol: str, limit: int = 3) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip()
        if not title or not link:
            continue
        news_id = hashlib.sha256(f"{symbol}:{link}".encode("utf-8")).hexdigest()[:16]
        items.append(
            {
                "news_id": news_id,
                "symbol": symbol,
                "title": title,
                "url": link,
                "published_at": pub_date or datetime.now(timezone.utc).isoformat(),
                "source": "google_news_rss",
            }
        )
    return items


def fetch_news_for_symbols(symbols: list[str], per_symbol: int = 2, timeout: int = 10) -> tuple[list[dict[str, Any]], bool]:
    """Fetch bounded RSS news. Trips circuit breaker immediately on HTTP 429/503."""
    all_items: list[dict[str, Any]] = []
    circuit_tripped = False
    for sym in symbols:
        query = quote_plus(sym.replace(".IS", " hisse").replace("-USD", " crypto"))
        url = f"https://news.google.com/rss/search?q={query}&hl=tr&gl=TR&ceid=TR:tr"
        req = Request(url, headers={"User-Agent": "FinansalRadar/1.0"})
        try:
            with urlopen(req, timeout=timeout) as resp:
                xml_text = resp.read().decode("utf-8", errors="replace")
            all_items.extend(parse_google_news_rss(xml_text, symbol=sym, limit=per_symbol))
        except HTTPError as exc:
            if exc.code in {429, 503}:
                circuit_tripped = True
                break
        except Exception:
            continue
    return all_items, circuit_tripped
