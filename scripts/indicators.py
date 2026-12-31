"""Technical indicators & orderbook/trade analytics (pure Python, zero-fill prohibited)."""

import math
from typing import Dict, List, Optional
from integrity import clean_float, round_opt
from config import WALL_MULTIPLIER, LARGE_TRADE_KRW, TRADE_WINDOWS_MIN


def _sma(values: List[float], period: int) -> Optional[float]:
    if len(values) < period or period <= 0:
        return None
    return sum(values[-period:]) / period


def _ema_series(values: List[float], period: int) -> List[Optional[float]]:
    n = len(values)
    if n < period or period <= 0:
        return [None] * n
    k = 2.0 / (period + 1)
    out: List[Optional[float]] = [None] * (period - 1)
    ema = sum(values[:period]) / period
    out.append(ema)
    for v in values[period:]:
        ema = (v - ema) * k + ema
        out.append(ema)
    return out


def compute_rsi(closes: List[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(1, period + 1):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for i in range(period + 1, len(closes)):
        diff = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(diff, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-diff, 0.0)) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round_opt(100.0 - (100.0 / (1.0 + rs)), 2)


def compute_macd(closes: List[float], fast: int = 12, slow: int = 26, signal: int = 9) -> Dict[str, Optional[float]]:
    if len(closes) < slow + signal:
        return {"macd": None, "signal": None, "histogram": None}
    ema_fast = _ema_series(closes, fast)
    ema_slow = _ema_series(closes, slow)
    macd_line = []
    for f_v, s_v in zip(ema_fast, ema_slow):
        if f_v is not None and s_v is not None:
            macd_line.append(f_v - s_v)
    if len(macd_line) < signal:
        return {"macd": None, "signal": None, "histogram": None}
    sig_series = _ema_series(macd_line, signal)
    m_val = macd_line[-1]
    s_val = sig_series[-1]
    if s_val is None:
        return {"macd": round_opt(m_val, 6), "signal": None, "histogram": None}
    return {
        "macd": round_opt(m_val, 6),
        "signal": round_opt(s_val, 6),
        "histogram": round_opt(m_val - s_val, 6),
    }


def compute_atr(candles: List[dict], period: int = 14) -> Dict[str, Optional[float]]:
    if len(candles) < period + 1:
        return {"atr": None, "atr_pct": None}
    trs = []
    for i in range(1, len(candles)):
        h = candles[i]["h"]
        l = candles[i]["l"]
        prev_c = candles[i - 1]["c"]
        tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
        trs.append(tr)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    last_c = candles[-1]["c"]
    atr_pct = (atr / last_c * 100.0) if last_c > 0 else None
    return {"atr": round_opt(atr, 6), "atr_pct": round_opt(atr_pct, 3)}


def compute_bollinger(closes: List[float], period: int = 20, mult: float = 2.0) -> Dict[str, Optional[float]]:
    if len(closes) < period:
        return {"upper": None, "middle": None, "lower": None, "bandwidth_pct": None, "percent_b": None}
    window = closes[-period:]
    mid = sum(window) / period
    var = sum((x - mid) ** 2 for x in window) / period
    std = math.sqrt(var)
    upper = mid + mult * std
    lower = mid - mult * std
    bw = ((upper - lower) / mid * 100.0) if mid > 0 else None
    pb = ((closes[-1] - lower) / (upper - lower)) if (upper - lower) > 0 else None
    return {
        "upper": round_opt(upper, 6),
        "middle": round_opt(mid, 6),
        "lower": round_opt(lower, 6),
        "bandwidth_pct": round_opt(bw, 3),
        "percent_b": round_opt(pb, 4),
    }


def compute_support_resistance(candles: List[dict], lookback: int = 40) -> Dict[str, Optional[float]]:
    if len(candles) < 5:
        return {"support_1": None, "support_2": None, "resistance_1": None, "resistance_2": None}
    recent = candles[-min(len(candles), lookback):]
    lows = [c["l"] for c in recent]
    highs = [c["h"] for c in recent]
    last_c = recent[-1]["c"]

    swing_lows = [
        recent[i]["l"] for i in range(1, len(recent) - 1)
        if recent[i]["l"] <= recent[i - 1]["l"] and recent[i]["l"] <= recent[i + 1]["l"]
    ]
    swing_highs = [
        recent[i]["h"] for i in range(1, len(recent) - 1)
        if recent[i]["h"] >= recent[i - 1]["h"] and recent[i]["h"] >= recent[i + 1]["h"]
    ]

    supports = sorted({p for p in swing_lows if p <= last_c}, reverse=True)
    resistances = sorted({p for p in swing_highs if p >= last_c})

    s1 = supports[0] if len(supports) >= 1 else min(lows)
    s2 = supports[1] if len(supports) >= 2 else min(lows)
    r1 = resistances[0] if len(resistances) >= 1 else max(highs)
    r2 = resistances[1] if len(resistances) >= 2 else max(highs)

    return {
        "support_1": round_opt(s1, 6),
        "support_2": round_opt(s2, 6),
        "resistance_1": round_opt(r1, 6),
        "resistance_2": round_opt(r2, 6),
    }


def compute_indicators_for_timeframe(candles: List[dict], intraday_high: Optional[float] = None) -> Dict[str, object]:
    if not candles:
        return {
            "rsi_14": None,
            "macd": {"macd": None, "signal": None, "histogram": None},
            "atr_14": {"atr": None, "atr_pct": None},
            "ma": {"ma5": None, "ma20": None, "ma60": None, "ma120": None},
            "bollinger_20_2": {"upper": None, "middle": None, "lower": None, "bandwidth_pct": None, "percent_b": None},
            "volume_growth_pct": None,
            "support_resistance": {"support_1": None, "support_2": None, "resistance_1": None, "resistance_2": None},
            "drawdown_from_day_high_pct": None,
            "short_term_trend": None,
            "volatility_20_pct": None,
        }

    closes = [c["c"] for c in candles]
    vols = [c["v"] for c in candles]
    last_c = closes[-1]

    ma5 = round_opt(_sma(closes, 5), 6)
    ma20 = round_opt(_sma(closes, 20), 6)
    ma60 = round_opt(_sma(closes, 60), 6)
    ma120 = round_opt(_sma(closes, 120), 6)

    vol_growth = None
    if len(vols) >= 21:
        prev_avg = sum(vols[-21:-1]) / 20.0
        if prev_avg > 0:
            vol_growth = round_opt(((vols[-1] - prev_avg) / prev_avg) * 100.0, 2)

    dd_day_high = None
    if intraday_high and intraday_high > 0:
        dd_day_high = round_opt(((last_c - intraday_high) / intraday_high) * 100.0, 3)

    trend = None
    if ma5 is not None and ma20 is not None:
        if last_c > ma5 > ma20:
            trend = "UP"
        elif last_c < ma5 < ma20:
            trend = "DOWN"
        else:
            trend = "SIDEWAYS"

    vol_20 = None
    if len(closes) >= 21:
        rets = []
        for i in range(-20, 0):
            if closes[i - 1] > 0:
                rets.append((closes[i] - closes[i - 1]) / closes[i - 1] * 100.0)
        if len(rets) == 20:
            mean_r = sum(rets) / 20.0
            vol_20 = round_opt(math.sqrt(sum((r - mean_r) ** 2 for r in rets) / 20.0), 4)

    return {
        "rsi_14": compute_rsi(closes, 14),
        "macd": compute_macd(closes),
        "atr_14": compute_atr(candles, 14),
        "ma": {"ma5": ma5, "ma20": ma20, "ma60": ma60, "ma120": ma120},
        "bollinger_20_2": compute_bollinger(closes, 20, 2.0),
        "volume_growth_pct": vol_growth,
        "support_resistance": compute_support_resistance(candles),
        "drawdown_from_day_high_pct": dd_day_high,
        "short_term_trend": trend,
        "volatility_20_pct": vol_20,
    }


def analyze_orderbook(ob: dict, prev_ob: Optional[dict] = None) -> dict:
    units = ob.get("orderbook_units") or []
    total_ask_size = sum(float(u["ask_size"]) for u in units)
    total_bid_size = sum(float(u["bid_size"]) for u in units)
    total_ask_krw = sum(float(u["ask_price"]) * float(u["ask_size"]) for u in units)
    total_bid_krw = sum(float(u["bid_price"]) * float(u["bid_size"]) for u in units)

    def _imbalance(n: int) -> Optional[float]:
        sub = units[:n]
        if not sub:
            return None
        b_krw = sum(float(u["bid_price"]) * float(u["bid_size"]) for u in sub)
        a_krw = sum(float(u["ask_price"]) * float(u["ask_size"]) for u in sub)
        denom = b_krw + a_krw
        if denom <= 0:
            return None
        return round_opt((b_krw - a_krw) / denom, 4)

    best_ask = float(units[0]["ask_price"]) if units else None
    best_bid = float(units[0]["bid_price"]) if units else None
    spread = round_opt(best_ask - best_bid, 8) if (best_ask and best_bid) else None
    mid = (best_ask + best_bid) / 2.0 if (best_ask and best_bid) else None
    spread_pct = round_opt((spread / mid) * 100.0, 4) if (spread is not None and mid and mid > 0) else None

    avg_ask_krw = (total_ask_krw / len(units)) if units else 0.0
    avg_bid_krw = (total_bid_krw / len(units)) if units else 0.0
    ask_walls = [
        {"level": idx + 1, "price": u["ask_price"], "size": u["ask_size"], "krw": round(u["ask_price"] * u["ask_size"], 2)}
        for idx, u in enumerate(units)
        if avg_ask_krw > 0 and (u["ask_price"] * u["ask_size"]) >= avg_ask_krw * WALL_MULTIPLIER
    ]
    bid_walls = [
        {"level": idx + 1, "price": u["bid_price"], "size": u["bid_size"], "krw": round(u["bid_price"] * u["bid_size"], 2)}
        for idx, u in enumerate(units)
        if avg_bid_krw > 0 and (u["bid_price"] * u["bid_size"]) >= avg_bid_krw * WALL_MULTIPLIER
    ]

    delta = None
    if prev_ob and prev_ob.get("orderbook_units"):
        p_units = prev_ob["orderbook_units"]
        p_ask_sz = sum(float(u["ask_size"]) for u in p_units)
        p_bid_sz = sum(float(u["bid_size"]) for u in p_units)
        p_ask_krw = sum(float(u["ask_price"]) * float(u["ask_size"]) for u in p_units)
        p_bid_krw = sum(float(u["bid_price"]) * float(u["bid_size"]) for u in p_units)
        delta = {
            "ask_size_change": round_opt(total_ask_size - p_ask_sz, 6),
            "bid_size_change": round_opt(total_bid_size - p_bid_sz, 6),
            "ask_krw_change": round_opt(total_ask_krw - p_ask_krw, 2),
            "bid_krw_change": round_opt(total_bid_krw - p_bid_krw, 2),
            "elapsed_sec": round_opt((ob.get("timestamp", 0) - prev_ob.get("timestamp", 0)) / 1000.0, 2)
            if ob.get("timestamp") and prev_ob.get("timestamp") else None,
        }

    return {
        "timestamp_ms": ob.get("timestamp"),
        "best_ask": best_ask,
        "best_bid": best_bid,
        "total_ask_size": round_opt(total_ask_size, 6),
        "total_bid_size": round_opt(total_bid_size, 6),
        "total_ask_krw": round_opt(total_ask_krw, 2),
        "total_bid_krw": round_opt(total_bid_krw, 2),
        "imbalance_top5": _imbalance(5),
        "imbalance_top10": _imbalance(10),
        "spread": spread,
        "spread_pct": spread_pct,
        "bid_walls": bid_walls,
        "ask_walls": ask_walls,
        "delta": delta,
        "raw_units": units,
    }


def analyze_trades(
    raw_trades: List[dict],
    ref_epoch_ms: int,
    raw_limit: int = 150,
    partial_api_failure: bool = False,
    truncated_by_page_limit: bool = False,
    pages_fetched: int = 0,
    ws_trades_merged: int = 0,
    rest_trades_fetched: int = 0,
) -> dict:
    """Compute 1/3/5/15/30m trade strength, net buy/sell KRW, ratios, large trades,
    and strict per-window coverage & completeness flags.
    NEVER marks incomplete orderflow as complete.
    """
    seen = set()
    cleaned = []
    for t in raw_trades or []:
        sid = t.get("sequential_id")
        if sid is not None:
            if sid in seen:
                continue
            seen.add(sid)
        price = clean_float(t.get("trade_price"), allow_zero=False, allow_negative=False)
        vol = clean_float(t.get("trade_volume"), allow_zero=False, allow_negative=False)
        ts = t.get("timestamp")
        if ts is None:
            ts = t.get("trade_timestamp")
        side = t.get("ask_bid")
        if None in (price, vol, ts) or side not in ("BID", "ASK"):
            continue
        cleaned.append({
            "ts": int(ts),
            "p": price,
            "v": round(vol, 8),
            "krw": round(price * vol, 2),
            "side": side,
            "sid": sid,
        })

    cleaned.sort(key=lambda x: x["ts"], reverse=True)
    if not cleaned:
        empty_windows = {}
        for mins in TRADE_WINDOWS_MIN:
            target_sec = mins * 60
            empty_windows[f"{mins}m"] = {
                "trade_count": 0,
                "strength_pct": None,
                "buy_krw": None,
                "sell_krw": None,
                "net_buy_krw": None,
                "buy_ratio_pct": None,
                "sell_ratio_pct": None,
                "target_sec": target_sec,
                "actual_covered_sec": 0.0,
                "coverage_ratio_pct": 0.0,
                "full_window_covered": False,
                "missing_data_possible": True,
                "data_completeness": "INCOMPLETE",
            }
        return {
            "status": "FAILED" if partial_api_failure else "NO_TRADES",
            "data_completeness": "INCOMPLETE",
            "collected_count": 0,
            "coverage_sec": 0.0,
            "oldest_trade_ts_ms": None,
            "newest_trade_ts_ms": None,
            "reference_epoch_ms": ref_epoch_ms,
            "pages_fetched": pages_fetched,
            "truncated_by_page_limit": truncated_by_page_limit,
            "partial_api_failure": partial_api_failure,
            "ws_trades_merged": ws_trades_merged,
            "rest_trades_fetched": rest_trades_fetched,
            "windows": empty_windows,
            "large_trades": [],
            "volume_spike_detected": None,
            "raw_trades": [],
        }

    newest_ts = cleaned[0]["ts"]
    oldest_ts = cleaned[-1]["ts"]
    coverage_sec = max(0.0, (ref_epoch_ms - oldest_ts) / 1000.0)

    windows = {}
    for mins in TRADE_WINDOWS_MIN:
        target_sec = mins * 60
        cutoff = ref_epoch_ms - target_sec * 1000
        in_win = [x for x in cleaned if x["ts"] >= cutoff]
        buy_krw = sum(x["krw"] for x in in_win if x["side"] == "BID")
        sell_krw = sum(x["krw"] for x in in_win if x["side"] == "ASK")
        total_krw = buy_krw + sell_krw
        buy_vol = sum(x["v"] for x in in_win if x["side"] == "BID")
        sell_vol = sum(x["v"] for x in in_win if x["side"] == "ASK")

        time_reached = oldest_ts <= cutoff
        covered = time_reached and (not partial_api_failure)
        actual_covered = min(coverage_sec, float(target_sec)) if not time_reached else float(target_sec)
        cov_ratio = round_opt((actual_covered / float(target_sec)) * 100.0, 2)

        strength = round_opt((buy_vol / sell_vol) * 100.0, 2) if sell_vol > 0 else (None if buy_vol == 0 else 999.99)
        buy_ratio = round_opt((buy_krw / total_krw) * 100.0, 2) if total_krw > 0 else None
        sell_ratio = round_opt((sell_krw / total_krw) * 100.0, 2) if total_krw > 0 else None

        windows[f"{mins}m"] = {
            "trade_count": len(in_win),
            "strength_pct": strength,
            "buy_krw": round_opt(buy_krw, 2),
            "sell_krw": round_opt(sell_krw, 2),
            "net_buy_krw": round_opt(buy_krw - sell_krw, 2),
            "buy_ratio_pct": buy_ratio,
            "sell_ratio_pct": sell_ratio,
            "target_sec": target_sec,
            "actual_covered_sec": round_opt(actual_covered, 1),
            "coverage_ratio_pct": cov_ratio,
            "full_window_covered": covered,
            "missing_data_possible": not covered,
            "data_completeness": "COMPLETE" if covered else "INCOMPLETE",
        }

    large_trades = [x for x in cleaned if x["krw"] >= LARGE_TRADE_KRW][:30]

    w1_buy = windows["1m"]["buy_krw"]
    w1_sell = windows["1m"]["sell_krw"]
    w15_buy = windows["15m"]["buy_krw"]
    w15_sell = windows["15m"]["sell_krw"]
    spike = None
    if None not in (w1_buy, w1_sell, w15_buy, w15_sell) and (w15_buy + w15_sell) > 0:
        w1_tot = w1_buy + w1_sell
        avg_1m = (w15_buy + w15_sell) / 15.0
        spike = (w1_tot >= avg_1m * 3.0) if avg_1m > 0 else False

    win30_complete = bool(windows["30m"]["full_window_covered"])
    overall_complete = win30_complete and (not partial_api_failure)
    if partial_api_failure:
        tr_status = "INCOMPLETE_API_ERROR"
    elif not win30_complete:
        tr_status = "INCOMPLETE_30M_TRUNCATED" if truncated_by_page_limit else "INCOMPLETE_30M_COVERAGE"
    else:
        tr_status = "COMPLETE"

    return {
        "status": tr_status,
        "data_completeness": "COMPLETE" if overall_complete else "INCOMPLETE",
        "collected_count": len(cleaned),
        "coverage_sec": round_opt(coverage_sec, 1),
        "oldest_trade_ts_ms": oldest_ts,
        "newest_trade_ts_ms": newest_ts,
        "reference_epoch_ms": ref_epoch_ms,
        "pages_fetched": pages_fetched,
        "truncated_by_page_limit": truncated_by_page_limit,
        "partial_api_failure": partial_api_failure,
        "ws_trades_merged": ws_trades_merged,
        "rest_trades_fetched": rest_trades_fetched,
        "windows": windows,
        "large_trades": large_trades,
        "volume_spike_detected": spike,
        "raw_trades": cleaned[:raw_limit],
    }
