"""Data sanitization, integrity verification, and GitHub file-size validation helpers.
Strictly prevents NaN, Infinity, invalid prices, duplicates, and zero-filling of missing data.
"""

import math
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from config import GITHUB_WARN_FILE_BYTES, GITHUB_MAX_FILE_BYTES


def clean_float(val: Any, allow_zero: bool = True, allow_negative: bool = True) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    if not allow_zero and f == 0.0:
        return None
    if not allow_negative and f < 0.0:
        return None
    return f


def round_opt(val: Optional[float], ndigits: int = 6) -> Optional[float]:
    f = clean_float(val)
    if f is None:
        return None
    return round(f, ndigits)


def epoch_ms_to_utc_iso(ms: Optional[int]) -> Optional[str]:
    if ms is None:
        return None
    try:
        return datetime.fromtimestamp(float(ms) / 1000.0, tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def sanitize_recursive(obj: Any) -> Any:
    """Recursively replace any NaN/Infinity with None so strict JSON never breaks."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: sanitize_recursive(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_recursive(v) for v in obj]
    return obj


def dedupe_and_validate_candles(raw_candles: List[dict]) -> Tuple[List[dict], Dict[str, int]]:
    """
    Validate and normalize Upbit candles to chronological order (oldest -> newest).
    Returns compact normalized candle list + validation counters.
    """
    seen_ts = set()
    valid = []
    stats = {"duplicates_removed": 0, "invalid_removed": 0}

    for c in raw_candles or []:
        ts = c.get("candle_date_time_utc") or c.get("t")
        if not ts:
            stats["invalid_removed"] += 1
            continue
        if ts in seen_ts:
            stats["duplicates_removed"] += 1
            continue

        o = clean_float(c.get("opening_price", c.get("o")), allow_zero=False, allow_negative=False)
        h = clean_float(c.get("high_price", c.get("h")), allow_zero=False, allow_negative=False)
        l = clean_float(c.get("low_price", c.get("l")), allow_zero=False, allow_negative=False)
        cl = clean_float(c.get("trade_price", c.get("c")), allow_zero=False, allow_negative=False)
        v = clean_float(c.get("candle_acc_trade_volume", c.get("v")), allow_zero=True, allow_negative=False)
        q = clean_float(c.get("candle_acc_trade_price", c.get("q")), allow_zero=True, allow_negative=False)

        if None in (o, h, l, cl, v) or h < l or h < max(o, cl) or l > min(o, cl):
            stats["invalid_removed"] += 1
            continue

        seen_ts.add(ts)
        valid.append({
            "t": ts,
            "o": o,
            "h": h,
            "l": l,
            "c": cl,
            "v": round(v, 8),
            "q": round(q, 2) if q is not None else None,
        })

    valid.sort(key=lambda x: x["t"])
    return valid, stats


def validate_orderbook(ob: Optional[dict]) -> Tuple[bool, Optional[str]]:
    if not ob or not isinstance(ob, dict):
        return False, "missing_orderbook"
    units = ob.get("orderbook_units")
    if not isinstance(units, list) or len(units) == 0:
        return False, "empty_orderbook_units"
    for u in units:
        ap = clean_float(u.get("ask_price"), allow_zero=False, allow_negative=False)
        bp = clean_float(u.get("bid_price"), allow_zero=False, allow_negative=False)
        asz = clean_float(u.get("ask_size"), allow_zero=True, allow_negative=False)
        bsz = clean_float(u.get("bid_size"), allow_zero=True, allow_negative=False)
        if None in (ap, bp, asz, bsz):
            return False, "invalid_orderbook_values"
    return True, None


def check_github_file_size(file_path: str) -> Dict[str, Any]:
    """Validate file size against GitHub's 50MB warning and 100MB hard limit."""
    size_bytes = os.path.getsize(file_path) if os.path.exists(file_path) else 0
    size_mb = round(size_bytes / (1024 * 1024), 2)
    return {
        "path": file_path,
        "size_bytes": size_bytes,
        "size_mb": size_mb,
        "exceeds_github_50mb_warning": size_bytes >= GITHUB_WARN_FILE_BYTES,
        "exceeds_github_100mb_limit": size_bytes >= GITHUB_MAX_FILE_BYTES,
        "github_pages_safe": size_bytes < GITHUB_MAX_FILE_BYTES,
    }
