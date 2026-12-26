"""CHARTIST-style Institutional Master Report Engine:
Multi-indicator consensus, Pivot Points (PP/R1/R2/S1/S2), TP1/TP2/TP3/SL, and Portfolio Allocation.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def compute_pivots(high: float, low: float, close: float) -> dict[str, float]:
    pp = (high + low + close) / 3.0
    r1 = 2 * pp - low
    s1 = 2 * pp - high
    r2 = pp + (high - low)
    s2 = pp - (high - low)
    return {
        "PP": round(pp, 2),
        "R1": round(r1, 2),
        "R2": round(r2, 2),
        "S1": round(s1, 2),
        "S2": round(s2, 2),
    }


def compute_tp_sl(price: float, trend: str) -> dict[str, float]:
    if trend == "BEARISH":
        return {
            "TP1": round(price * 0.975, 2),
            "TP2": round(price * 0.950, 2),
            "TP3": round(price * 0.915, 2),
            "SL": round(price * 1.025, 2),
        }
    return {
        "TP1": round(price * 1.025, 2),
        "TP2": round(price * 1.050, 2),
        "TP3": round(price * 1.085, 2),
        "SL": round(price * 0.975, 2),
    }


def recommend_allocation(avg_score: float) -> tuple[str, str]:
    if avg_score >= 70:
        return "GÜÇLÜ BOĞA / TREND TAKİP", "%75 Hisse-Varlık / %25 Nakit"
    if avg_score >= 55:
        return "POZİTİF / SEÇİCİ", "%60 Hisse-Varlık / %40 Nakit"
    if avg_score >= 45:
        return "NÖTR / DENGELİ", "%50 Hisse-Varlık / %50 Nakit"
    return "TEMKİNLİ / AYI BASKISI", "%25 Hisse-Varlık / %75 Nakit"


def build_master_report(snapshots: list[dict[str, Any]], events: list[dict[str, Any]]) -> dict[str, Any]:
    now = datetime.now(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    if not snapshots:
        return {
            "generated_at": now,
            "summary": {"total": 0, "avg_score": 0, "regime": "VERİ YOK", "allocation": "%100 Nakit"},
            "markets": {},
            "top_picks": [],
            "caution_list": [],
            "upcoming_events": events[:10],
        }

    avg_score = round(sum(float(s["score"]) for s in snapshots) / len(snapshots), 1)
    regime, allocation = recommend_allocation(avg_score)

    by_market: dict[str, dict[str, Any]] = {}
    for m in ("BIST", "NASDAQ", "CRYPTO"):
        m_rows = [s for s in snapshots if str(s["market"]).upper() == m]
        if not m_rows:
            continue
        m_avg = round(sum(float(x["score"]) for x in m_rows) / len(m_rows), 1)
        bull = sum(1 for x in m_rows if x["trend"] == "BULLISH")
        by_market[m] = {
            "count": len(m_rows),
            "avg_score": m_avg,
            "bullish_count": bull,
            "bullish_pct": round((bull / len(m_rows)) * 100, 1),
            "leader": sorted(m_rows, key=lambda x: x["score"], reverse=True)[0]["symbol"],
        }

    enriched = []
    for s in snapshots:
        price = float(s["price"])
        levels = compute_tp_sl(price, s["trend"])
        pivots = compute_pivots(price * 1.015, price * 0.985, price)
        sig = "GÜÇLÜ AL" if s["score"] >= 75 else ("AL" if s["score"] >= 60 else ("NÖTR" if s["score"] >= 45 else "SAT"))
        enriched.append({**s, "signal": sig, "levels": levels, "pivots": pivots})

    sorted_desc = sorted(enriched, key=lambda x: (x["score"], x["change_pct"]), reverse=True)
    return {
        "generated_at": now,
        "summary": {
            "total": len(snapshots),
            "avg_score": avg_score,
            "regime": regime,
            "allocation": allocation,
            "bullish_total": sum(1 for s in snapshots if s["trend"] == "BULLISH"),
        },
        "markets": by_market,
        "top_picks": sorted_desc[:8],
        "caution_list": [x for x in reversed(sorted_desc) if x["score"] < 50][:5],
        "upcoming_events": events[:10],
    }
