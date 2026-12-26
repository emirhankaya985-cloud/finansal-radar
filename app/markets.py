"""Multi-market scanner for BIST, NASDAQ, and Crypto (Coin) assets."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

WATCHLIST: dict[str, list[tuple[str, str]]] = {
    "BIST": [
        ("THYAO.IS", "Turk Hava Yollari"),
        ("ASELS.IS", "Aselsan"),
        ("TUPRS.IS", "Tupras"),
        ("EREGL.IS", "Eregli Demir Celik"),
        ("GARAN.IS", "Garanti BBVA"),
        ("AKBNK.IS", "Akbank"),
        ("SISE.IS", "Sisecam"),
        ("KCHOL.IS", "Koc Holding"),
        ("SAHOL.IS", "Sabanci Holding"),
        ("BIMAS.IS", "BIM Magazalar"),
    ],
    "NASDAQ": [
        ("AAPL", "Apple"),
        ("MSFT", "Microsoft"),
        ("NVDA", "NVIDIA"),
        ("AMZN", "Amazon"),
        ("GOOGL", "Alphabet"),
        ("META", "Meta Platforms"),
        ("TSLA", "Tesla"),
        ("AMD", "AMD"),
        ("NFLX", "Netflix"),
        ("QQQ", "Invesco QQQ ETF"),
        ("SNDK", "SanDisk"),
        ("RKLB", "Rocket Lab"),
        ("BE", "Bloom Energy"),
    ],
    "CRYPTO": [
        ("BTC-USD", "Bitcoin"),
        ("ETH-USD", "Ethereum"),
        ("SOL-USD", "Solana"),
        ("BNB-USD", "BNB"),
        ("XRP-USD", "XRP"),
        ("AVAX-USD", "Avalanche"),
    ],
    "COMMODITY": [
        ("GC=F", "Ons Altin (Gold)"),
        ("SI=F", "Ons Gumus (Silver)"),
        ("HG=F", "Bakir (Copper)"),
        ("BZ=F", "Brent Petrol"),
        ("CL=F", "WTI Ham Petrol"),
    ],
}


def compute_rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) <= period:
        return None
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def score_asset(closes: list[float]) -> tuple[float, float, float | None, str, int]:
    price = round(float(closes[-1]), 4)
    prev = float(closes[-2]) if len(closes) >= 2 else price
    change_pct = round(((price - prev) / prev * 100.0) if prev else 0.0, 2)
    rsi = compute_rsi(closes, 14)
    sma20 = sum(closes[-20:]) / min(len(closes), 20)
    sma50 = sum(closes[-50:]) / min(len(closes), 50)

    score = 50
    if price > sma20:
        score += 15
    else:
        score -= 10
    if sma20 > sma50:
        score += 15
    else:
        score -= 10
    if rsi is not None:
        if 40 <= rsi <= 65:
            score += 10
        elif rsi < 30:
            score += 12
        elif rsi > 75:
            score -= 12
    if change_pct > 1.5:
        score += 8
    elif change_pct < -2.0:
        score -= 8

    score = max(0, min(100, int(score)))
    trend = "BULLISH" if score >= 65 else ("BEARISH" if score <= 40 else "NEUTRAL")
    return price, change_pct, rsi, trend, score


def scan_markets(markets: list[str] | None = None, custom_watchlist: dict[str, list[tuple[str, str]]] | None = None) -> list[dict[str, Any]]:
    import json
    import yfinance as yf
    from app.indicators import evaluate_45_indicators

    source_wl = custom_watchlist if custom_watchlist is not None else WATCHLIST
    selected = [m.upper() for m in (markets or list(source_wl.keys())) if m.upper() in source_wl]
    now = datetime.now(timezone.utc).isoformat()
    results: list[dict[str, Any]] = []

    for market in selected:
        for symbol, name in source_wl[market]:
            try:
                hist = yf.Ticker(symbol).history(period="1y", interval="1d")
                if hist is None or hist.empty or "Close" not in hist:
                    continue
                hist = hist.dropna(subset=["Close"])
                if len(hist) < 2:
                    continue
                closes = [float(x) for x in hist["Close"].tolist()]
                opens = [float(x) for x in hist["Open"].tolist()] if "Open" in hist else closes
                highs = [float(x) for x in hist["High"].tolist()] if "High" in hist else closes
                lows = [float(x) for x in hist["Low"].tolist()] if "Low" in hist else closes
                volumes = [float(x) for x in hist["Volume"].tolist()] if "Volume" in hist else [0.0] * len(closes)
                ev = evaluate_45_indicators(opens, highs, lows, closes, volumes)
                results.append(
                    {
                        "symbol": symbol,
                        "market": market,
                        "name": name,
                        "price": ev["price"],
                        "change_pct": ev["change_pct"],
                        "rsi14": ev["rsi14"],
                        "trend": ev["trend"],
                        "score": ev["score"],
                        "pos_count": ev["pos_count"],
                        "indicators_json": json.dumps({"matrix": ev["matrix"], "stats": ev["stats"]}, ensure_ascii=False),
                        "updated_at": now,
                    }
                )
            except Exception:
                continue
    return results
