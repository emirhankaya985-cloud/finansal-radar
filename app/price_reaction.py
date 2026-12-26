"""Post-news / post-event price reaction calculator (never fabricates incomplete sessions)."""
from __future__ import annotations

from typing import Any


def compute_price_reaction(event_date: str, daily_closes: list[tuple[str, float]]) -> dict[str, Any]:
    """Compute completed next-session price reaction after event_date (YYYY-MM-DD)."""
    ordered = sorted(daily_closes, key=lambda x: x[0])
    before = [c for d, c in ordered if d <= event_date]
    after = [(d, c) for d, c in ordered if d > event_date]
    if not before or not after:
        return {"status": "pending", "reaction_pct": None, "reaction_date": None}
    base_close = float(before[-1])
    next_date, next_close = after[0]
    if base_close == 0:
        return {"status": "invalid_base", "reaction_pct": None, "reaction_date": next_date}
    pct = round(((float(next_close) - base_close) / base_close) * 100.0, 2)
    return {"status": "completed", "reaction_pct": pct, "reaction_date": next_date}
