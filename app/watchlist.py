"""TradingView watchlist parser (compatible with market-calendar-bot TXT exports)."""
from __future__ import annotations

from pathlib import Path


def parse_tradingview_entry(raw: str) -> tuple[str, str] | None:
    token = raw.strip().upper()
    if not token or token.startswith("#"):
        return None
    if ":" in token:
        exchange, sym = token.split(":", 1)
    else:
        exchange, sym = "", token
    sym = sym.strip()
    if not sym:
        return None
    if exchange == "BIST":
        return ("BIST", sym if sym.endswith(".IS") else f"{sym}.IS")
    if exchange in {"NASDAQ", "NYSE", "AMEX"}:
        return ("NASDAQ", sym)
    if exchange in {"BINANCE", "COINBASE", "CRYPTO"} or sym.endswith(("USDT", "-USD")):
        base = sym.replace("USDT", "").replace("-USD", "")
        return ("CRYPTO", f"{base}-USD")
    if sym.endswith(".IS"):
        return ("BIST", sym)
    return ("NASDAQ", sym)


def load_tradingview_watchlist(path: Path) -> dict[str, list[tuple[str, str]]]:
    grouped: dict[str, list[tuple[str, str]]] = {"BIST": [], "NASDAQ": [], "CRYPTO": []}
    if not path.exists():
        return grouped
    seen: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for part in line.split(","):
            parsed = parse_tradingview_entry(part)
            if not parsed:
                continue
            market, symbol = parsed
            if symbol in seen:
                continue
            seen.add(symbol)
            grouped[market].append((symbol, symbol))
    return grouped
