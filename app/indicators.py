"""45-Indicator Technical Consensus Engine (15 MA + 15 Oscillators + 15 Volatility/Volume).
Produces 1-by-1 granular 0..100 score = round(positive_count / 45 * 100).
"""
from __future__ import annotations

import math
from typing import Any


def _sma(vals: list[float], n: int) -> float:
    w = vals[-n:] if len(vals) >= n else vals
    return sum(w) / len(w) if w else 0.0


def _ema_series(vals: list[float], n: int) -> list[float]:
    if not vals:
        return []
    k = 2.0 / (n + 1.0)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _wma(vals: list[float], n: int) -> float:
    w = vals[-n:] if len(vals) >= n else vals
    if not w:
        return 0.0
    weights = list(range(1, len(w) + 1))
    return sum(v * wt for v, wt in zip(w, weights)) / sum(weights)


def _rsi(closes: list[float], n: int = 14) -> float:
    if len(closes) <= n:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[-n:]) / n
    al = sum(losses[-n:]) / n
    if al == 0:
        return 100.0
    return round(100.0 - (100.0 / (1.0 + ag / al)), 2)


def evaluate_45_indicators(
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
) -> dict[str, Any]:
    """Evaluate all 45 technical indicators and return granular score (0-100), pos/neg counts, and matrix."""
    c = closes[-1]
    prev_c = closes[-2] if len(closes) >= 2 else c
    n = len(closes)
    matrix: list[dict[str, Any]] = []

    def add(name: str, cat: str, bullish: bool, detail: str) -> None:
        matrix.append({"name": name, "category": cat, "bullish": bool(bullish), "detail": detail})

    # === 1. HAREKETLI ORTALAMALAR (15) ===
    for p in (5, 10, 20, 50, 100, 200):
        val = _sma(closes, p)
        add(f"SMA {p}", "MA", c >= val, f"{val:.2f}")

    for p in (9, 21, 34, 55):
        val = _ema_series(closes, p)[-1]
        add(f"EMA {p}", "MA", c >= val, f"{val:.2f}")

    wma20 = _wma(closes, 20)
    add("WMA 20", "MA", c >= wma20, f"{wma20:.2f}")

    vw_num = sum(cl * vl for cl, vl in zip(closes[-20:], volumes[-20:]))
    vw_den = sum(volumes[-20:]) or 1.0
    vwma20 = vw_num / vw_den
    add("VWMA 20", "MA", c >= vwma20, f"{vwma20:.2f}")

    # Hull MA 9 approximation
    hma9 = 2 * _wma(closes, 4) - _wma(closes, 9)
    add("Hull MA 9", "MA", c >= hma9, f"{hma9:.2f}")

    # Ichimoku TK
    tenkan = (max(highs[-9:]) + min(lows[-9:])) / 2.0
    kijun = (max(highs[-26:]) + min(lows[-26:])) / 2.0
    add("Ichimoku (TK)", "MA", tenkan >= kijun, f"T:{tenkan:.2f} K:{kijun:.2f}")

    # SuperTrend (10,3) proxy via ATR10
    trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])) for i in range(max(1, n - 14), n)]
    atr10 = sum(trs[-10:]) / max(1, len(trs[-10:]))
    hl2 = (highs[-1] + lows[-1]) / 2.0
    st_band = hl2 - 3.0 * atr10 if c >= _sma(closes, 10) else hl2 + 3.0 * atr10
    add("SuperTrend (10,3)", "MA", c >= st_band, f"{st_band:.2f}")

    # === 2. OSILATORLER & IVME (15) ===
    rsi14 = _rsi(closes, 14)
    add("RSI 14", "OSC", 50.0 <= rsi14 <= 75.0 or rsi14 < 30.0, f"{rsi14:.1f}")

    lo14, hi14 = min(lows[-14:]), max(highs[-14:])
    stoch_k = ((c - lo14) / (hi14 - lo14) * 100.0) if hi14 > lo14 else 50.0
    add("Stochastic %K", "OSC", stoch_k >= 50.0 or stoch_k < 20.0, f"{stoch_k:.1f}")

    rsi_hist = [_rsi(closes[: i + 1], 14) for i in range(max(15, n - 14), n)]
    s_lo, s_hi = (min(rsi_hist), max(rsi_hist)) if rsi_hist else (0.0, 100.0)
    stoch_rsi = ((rsi14 - s_lo) / (s_hi - s_lo) * 100.0) if s_hi > s_lo else 50.0
    add("Stoch RSI (14)", "OSC", stoch_rsi >= 50.0, f"{stoch_rsi:.1f}")

    ema12 = _ema_series(closes, 12)
    ema26 = _ema_series(closes, 26)
    macd_line = [a - b for a, b in zip(ema12, ema26)]
    macd_sig = _ema_series(macd_line, 9)
    macd_hist = macd_line[-1] - macd_sig[-1]
    add("MACD Cizgisi", "OSC", macd_line[-1] >= macd_sig[-1], f"{macd_line[-1]:.2f}")
    add("MACD Histogrami", "OSC", macd_hist >= 0.0, f"{macd_hist:.2f}")

    tps = [(h + l + cl) / 3.0 for h, l, cl in zip(highs[-20:], lows[-20:], closes[-20:])]
    tp_sma = sum(tps) / len(tps)
    mad = sum(abs(x - tp_sma) for x in tps) / len(tps) or 1e-9
    cci20 = (tps[-1] - tp_sma) / (0.015 * mad)
    add("CCI 20", "OSC", cci20 >= 0.0, f"{cci20:.1f}")

    plus_dm = sum(max(highs[i] - highs[i - 1], 0.0) for i in range(max(1, n - 14), n))
    minus_dm = sum(max(lows[i - 1] - lows[i], 0.0) for i in range(max(1, n - 14), n))
    add("ADX DMI (+DI/-DI)", "OSC", plus_dm >= minus_dm, f"+:{plus_dm:.1f} -:{minus_dm:.1f}")

    mids = [(h + l) / 2.0 for h, l in zip(highs, lows)]
    ao = _sma(mids, 5) - _sma(mids, 34)
    add("Awesome Osc (AO)", "OSC", ao >= 0.0, f"{ao:.2f}")

    mom10 = c - (closes[-11] if n >= 11 else closes[0])
    add("Momentum 10", "OSC", mom10 >= 0.0, f"{mom10:.2f}")

    base12 = closes[-13] if n >= 13 else closes[0]
    roc12 = ((c - base12) / base12 * 100.0) if base12 else 0.0
    add("ROC (12)", "OSC", roc12 >= 0.0, f"{roc12:.2f}%")

    will_r = ((hi14 - c) / (hi14 - lo14) * -100.0) if hi14 > lo14 else -50.0
    add("Williams %R (14)", "OSC", will_r >= -50.0, f"{will_r:.1f}")

    mid14 = (hi14 + lo14) / 2.0
    smi = ((c - mid14) / ((hi14 - lo14) / 2.0) * 100.0) if hi14 > lo14 else 0.0
    add("Ergodic SMI", "OSC", smi >= 0.0, f"{smi:.1f}")

    bp7 = sum(closes[i] - min(lows[i], closes[i - 1]) for i in range(max(1, n - 7), n))
    tr7 = sum(max(highs[i], closes[i - 1]) - min(lows[i], closes[i - 1]) for i in range(max(1, n - 7), n)) or 1e-9
    uo = (bp7 / tr7) * 100.0
    add("Ultimate Osc", "OSC", uo >= 50.0, f"{uo:.1f}")

    e1 = _ema_series(closes, 15)
    e2 = _ema_series(e1, 15)
    e3 = _ema_series(e2, 15)
    trix = ((e3[-1] - e3[-2]) / e3[-2] * 100.0) if len(e3) >= 2 and e3[-2] else 0.0
    add("TRIX (15)", "OSC", trix >= 0.0, f"{trix:.3f}")

    ema13 = _ema_series(closes, 13)[-1]
    bull_pow = highs[-1] - ema13
    bear_pow = lows[-1] - ema13
    add("Elder Ray", "OSC", (bull_pow + bear_pow) >= 0.0, f"B:{bull_pow:.2f}")

    # === 3. VOLATILITE & HACIM (15) ===
    sma20 = _sma(closes, 20)
    std20 = math.sqrt(sum((x - sma20) ** 2 for x in closes[-20:]) / max(1, len(closes[-20:])))
    bb_pct = ((c - (sma20 - 2 * std20)) / (4 * std20)) if std20 > 0 else 0.5
    add("Bollinger %B", "VOL", bb_pct >= 0.5, f"{bb_pct:.2f}")

    ema20 = _ema_series(closes, 20)[-1]
    add("Keltner Kanali", "VOL", c >= ema20, f"{ema20:.2f}")

    don_mid = (max(highs[-20:]) + min(lows[-20:])) / 2.0
    add("Donchian Kanali", "VOL", c >= don_mid, f"{don_mid:.2f}")

    sar_bull = c >= _sma(lows, 5)
    add("Parabolic SAR", "VOL", sar_bull, "Boga" if sar_bull else "Ayi")

    mfv = [(((cl - lo) - (hi - cl)) / (hi - lo) * vl) if hi > lo else 0.0 for hi, lo, cl, vl in zip(highs[-20:], lows[-20:], closes[-20:], volumes[-20:])]
    cmf = sum(mfv) / (sum(volumes[-20:]) or 1.0)
    add("Chaikin MF (CMF)", "VOL", cmf >= 0.0, f"{cmf:.3f}")

    pos_mf, neg_mf = 0.0, 0.0
    for i in range(max(1, n - 14), n):
        tp_cur = (highs[i] + lows[i] + closes[i]) / 3.0
        tp_prv = (highs[i - 1] + lows[i - 1] + closes[i - 1]) / 3.0
        if tp_cur >= tp_prv:
            pos_mf += tp_cur * volumes[i]
        else:
            neg_mf += tp_cur * volumes[i]
    mfi = 100.0 - (100.0 / (1.0 + pos_mf / (neg_mf or 1e-9)))
    add("Money Flow (MFI)", "VOL", mfi >= 50.0, f"{mfi:.1f}")

    obv = [0.0]
    for i in range(1, n):
        obv.append(obv[-1] + (volumes[i] if closes[i] > closes[i - 1] else (-volumes[i] if closes[i] < closes[i - 1] else 0.0)))
    add("OBV Trend", "VOL", obv[-1] >= _sma(obv, 10), "Yukselis" if obv[-1] >= _sma(obv, 10) else "Dusus")

    vol_sma20 = _sma(volumes, 20)
    add("Hacim vs SMA20", "VOL", volumes[-1] >= vol_sma20, f"{volumes[-1]:.0f}")

    dm_mid = ((highs[-1] + lows[-1]) / 2.0) - ((highs[-2] + lows[-2]) / 2.0) if n >= 2 else 0.0
    add("Ease of Movement", "VOL", dm_mid >= 0.0, f"{dm_mid:.2f}")

    vp = sum(abs(highs[i] - lows[i - 1]) for i in range(max(1, n - 14), n))
    vm = sum(abs(lows[i] - highs[i - 1]) for i in range(max(1, n - 14), n))
    add("Vortex (VI+/VI-)", "VOL", vp >= vm, f"+:{vp:.1f} -:{vm:.1f}")

    roc14 = ((c - (closes[-15] if n >= 15 else closes[0])) / (closes[-15] if n >= 15 else closes[0] or 1.0)) * 100.0
    roc11 = ((c - (closes[-12] if n >= 12 else closes[0])) / (closes[-12] if n >= 12 else closes[0] or 1.0)) * 100.0
    coppock = roc14 + roc11
    add("Coppock Egrisi", "VOL", coppock >= 0.0, f"{coppock:.2f}")

    kst = roc11 + 2 * roc14
    add("Know Sure Thing", "VOL", kst >= 0.0, f"{kst:.2f}")

    hl_span = _sma([h - l for h, l in zip(highs[-10:], lows[-10:])], 10)
    hl_prev = _sma([h - l for h, l in zip(highs[-25:-10], lows[-25:-10])], 15) or hl_span or 1.0
    add("Mass Index (25)", "VOL", (hl_span / hl_prev) <= 1.25, f"{(hl_span/hl_prev):.2f}")

    up_s = sum(max(closes[i] - closes[i - 1], 0.0) for i in range(max(1, n - 14), n))
    dn_s = sum(max(closes[i - 1] - closes[i], 0.0) for i in range(max(1, n - 14), n))
    cmo = ((up_s - dn_s) / (up_s + dn_s) * 100.0) if (up_s + dn_s) > 0 else 0.0
    add("Chande Mom (CMO)", "VOL", cmo >= 0.0, f"{cmo:.1f}")

    x_raw = max(-0.99, min(0.99, 2.0 * ((c - lo14) / (hi14 - lo14) - 0.5) if hi14 > lo14 else 0.0))
    fisher = 0.5 * math.log((1.0 + x_raw) / (1.0 - x_raw))
    add("Fisher Transform", "VOL", fisher >= 0.0, f"{fisher:.2f}")

    pos_count = sum(1 for item in matrix if item["bullish"])
    total = len(matrix)
    score = round((pos_count / total) * 100)
    change_pct = round(((c - prev_c) / prev_c * 100.0) if prev_c else 0.0, 2)
    trend = "BULLISH" if score >= 51 else ("BEARISH" if score <= 45 else "NEUTRAL")
    ema50 = _ema_series(closes, 50)[-1]
    ema200 = _ema_series(closes, 200)[-1]
    hi52 = max(highs[-252:]) if highs else c
    lo52 = min(lows[-252:]) if lows else c
    base_1m = closes[-22] if n >= 22 else closes[0]

    # 985 Gelismis Analiz: Pivot Support/Resistance (pivotLen=10), Donchian 20, Bollinger 20/2, ATR14 x 2 Stop, RelVol
    pivot_len = 10
    res_pivots, sup_pivots = [], []
    if n > pivot_len * 2:
        for i in range(pivot_len, n - pivot_len):
            if highs[i] == max(highs[i - pivot_len : i + pivot_len + 1]):
                res_pivots.append(highs[i])
            if lows[i] == min(lows[i - pivot_len : i + pivot_len + 1]):
                sup_pivots.append(lows[i])
    above_res = [lvl for lvl in res_pivots[-6:] if lvl > c]
    below_sup = [lvl for lvl in sup_pivots[-6:] if lvl < c]
    nearest_res = round(min(above_res), 2) if above_res else round(max(highs[-20:]), 2)
    nearest_sup = round(max(below_sup), 2) if below_sup else round(min(lows[-20:]), 2)
    res_dist_pct = round(((nearest_res / c) - 1.0) * 100.0, 2) if c else 0.0
    sup_dist_pct = round((1.0 - (nearest_sup / c)) * 100.0, 2) if c else 0.0
    atr14 = sum(trs[-14:]) / max(1, len(trs[-14:]))
    long_stop = round(c - atr14 * 2.0, 2)
    dc_high = round(max(highs[-20:]), 2)
    dc_low = round(min(lows[-20:]), 2)
    bb_upper = round(sma20 + 2.0 * std20, 2)
    bb_lower = round(sma20 - 2.0 * std20, 2)
    rel_vol = round((volumes[-1] / vol_sma20), 2) if vol_sma20 > 0 else 0.0

    stats = {
        "ema50_dist_pct": round(((c - ema50) / ema50 * 100.0) if ema50 else 0.0, 2),
        "ema200_dist_pct": round(((c - ema200) / ema200 * 100.0) if ema200 else 0.0, 2),
        "ret_1m_pct": round(((c - base_1m) / base_1m * 100.0) if base_1m else 0.0, 2),
        "high_52w": round(hi52, 2),
        "low_52w": round(lo52, 2),
        "from_52w_high_pct": round(((c - hi52) / hi52 * 100.0) if hi52 else 0.0, 2),
        "nearest_res": nearest_res,
        "nearest_sup": nearest_sup,
        "res_dist_pct": res_dist_pct,
        "sup_dist_pct": sup_dist_pct,
        "dc_high": dc_high,
        "dc_low": dc_low,
        "bb_upper": bb_upper,
        "bb_lower": bb_lower,
        "atr14": round(atr14, 2),
        "long_stop": long_stop,
        "rel_vol": rel_vol,
    }
    return {
        "price": round(float(c), 4),
        "change_pct": change_pct,
        "rsi14": rsi14,
        "trend": trend,
        "score": int(score),
        "pos_count": pos_count,
        "total_indicators": total,
        "matrix": matrix,
        "stats": stats,
    }
