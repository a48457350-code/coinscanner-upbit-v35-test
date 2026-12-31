"""CoinScanner v3.6.1 FULL MARKET DATA Collector.
- Collects complete precision data for ALL Upbit KRW markets (no coin limit, no screening exclusion,
  no built-in buy recommendation).
- Phase 1: 7-timeframe candles (120 each) for ALL KRW markets with incremental cache.
- Phase 2: Synchronized refresh of trades (500-tick pagination up to 20 pages + continuous WS bridge),
  batch tickers, and batch orderbooks around a unified reference timestamp.
- Strict integrity: incomplete 30m trade coverage, mid-pagination API failures, or stale data
  are NEVER marked OK.
- Dual output: Full raw JSON + All-market Analysis Lite JSON (with GitHub file size checks).
"""

import argparse
import gzip
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
import requests

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from config import (
    VERSION,
    BUILD_TAG,
    UPBIT_REST_BASE,
    MAJOR_MARKETS,
    TIMEFRAMES,
    TICKER_BATCH_SIZE,
    ORDERBOOK_BATCH_SIZE,
    MAX_WORKERS,
    TRADE_FETCH_COUNT,
    TRADE_MAX_PAGES,
    RAW_TRADES_JSON_LIMIT,
    MAX_TICKER_ORDERBOOK_SKEW_SEC,
    MAX_TRADE_TICKER_SKEW_SEC,
    MAX_STALE_TICKER_AGE_SEC,
    MAX_STALE_ORDERBOOK_AGE_SEC,
    MAX_STALE_TRADES_AGE_SEC,
)
from rate_limiter import DynamicRateLimiter, UpbitBanError
from integrity import (
    clean_float,
    round_opt,
    epoch_ms_to_utc_iso,
    sanitize_recursive,
    dedupe_and_validate_candles,
    validate_orderbook,
    check_github_file_size,
)
from indicators import (
    compute_indicators_for_timeframe,
    analyze_orderbook,
    analyze_trades,
)
from ws_snapshot import UpbitWebSocketCollector


def chunked(items: List[str], size: int) -> List[List[str]]:
    return [items[i:i + size] for i in range(0, len(items), size)]


def load_candle_cache(cache_path: str) -> Dict[str, Dict[str, List[dict]]]:
    if not cache_path or not os.path.exists(cache_path):
        return {}
    try:
        if cache_path.endswith(".gz"):
            with gzip.open(cache_path, "rt", encoding="utf-8") as f:
                data = json.load(f)
        else:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_candle_cache(cache_path: str, cache_data: Dict[str, Dict[str, List[dict]]]):
    if not cache_path:
        return
    os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
    if cache_path.endswith(".gz"):
        with gzip.open(cache_path, "wt", encoding="utf-8") as f:
            json.dump(cache_data, f, separators=(",", ":"), ensure_ascii=False)
    else:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache_data, f, separators=(",", ":"), ensure_ascii=False)


def build_lite_payload(full_payload: dict) -> dict:
    """Build all-market analysis-optimized lite JSON containing EVERY KRW market's:
    - risk_status, status, issues, freshness (including stale flags)
    - full basic ticker
    - core orderbook analytics (+ top 5 levels, omitting deep 15-level raw_units)
    - core trades/orderflow (all 1/3/5/15/30m windows & coverage flags, omitting raw_trades)
    - chart_integrity & latest candle per timeframe
    - ALL 7 timeframes' technical indicators (1m, 3m, 5m, 15m, 30m, 60m, 1d)
    """
    lite_markets = []
    for m in full_payload.get("markets") or []:
        ob = m.get("orderbook")
        lite_ob = None
        if isinstance(ob, dict):
            lite_ob = {
                "timestamp_ms": ob.get("timestamp_ms"),
                "best_ask": ob.get("best_ask"),
                "best_bid": ob.get("best_bid"),
                "total_ask_size": ob.get("total_ask_size"),
                "total_bid_size": ob.get("total_bid_size"),
                "total_ask_krw": ob.get("total_ask_krw"),
                "total_bid_krw": ob.get("total_bid_krw"),
                "imbalance_top5": ob.get("imbalance_top5"),
                "imbalance_top10": ob.get("imbalance_top10"),
                "spread": ob.get("spread"),
                "spread_pct": ob.get("spread_pct"),
                "bid_walls": ob.get("bid_walls"),
                "ask_walls": ob.get("ask_walls"),
                "delta": ob.get("delta"),
                "top5_units": (ob.get("raw_units") or [])[:5],
            }

        tr = m.get("trades")
        lite_tr = None
        if isinstance(tr, dict):
            large = tr.get("large_trades") or []
            lite_tr = {
                "status": tr.get("status"),
                "data_completeness": tr.get("data_completeness"),
                "collected_count": tr.get("collected_count"),
                "coverage_sec": tr.get("coverage_sec"),
                "oldest_trade_ts_ms": tr.get("oldest_trade_ts_ms"),
                "newest_trade_ts_ms": tr.get("newest_trade_ts_ms"),
                "pages_fetched": tr.get("pages_fetched"),
                "truncated_by_page_limit": tr.get("truncated_by_page_limit"),
                "partial_api_failure": tr.get("partial_api_failure"),
                "ws_trades_merged": tr.get("ws_trades_merged"),
                "rest_trades_fetched": tr.get("rest_trades_fetched"),
                "windows": tr.get("windows"),
                "large_trades_count": len(large),
                "large_trades_top5": large[:5],
                "volume_spike_detected": tr.get("volume_spike_detected"),
            }

        charts = m.get("charts") or {}
        latest_candles = {
            tf_key: (c_list[-1] if c_list else None)
            for tf_key, c_list in charts.items()
        }

        lite_markets.append({
            "market": m.get("market"),
            "korean_name": m.get("korean_name"),
            "english_name": m.get("english_name"),
            "status": m.get("status"),
            "issues": m.get("issues"),
            "risk_status": m.get("risk_status"),
            "freshness": m.get("freshness"),
            "ticker": m.get("ticker"),
            "orderbook": lite_ob,
            "trades": lite_tr,
            "chart_integrity": m.get("chart_integrity"),
            "latest_candles": latest_candles,
            "indicators": m.get("indicators"),
        })

    lite_meta = dict(full_payload.get("meta") or {})
    lite_meta["schema"] = "coinscanner-v3.6.1-full-market-lite"
    lite_meta["variant"] = "ANALYSIS_LITE_ALL_MARKETS"

    return sanitize_recursive({
        "meta": lite_meta,
        "summary": full_payload.get("summary"),
        "integrity": full_payload.get("integrity"),
        "markets": lite_markets,
    })


class FullMarketCollector:
    def __init__(
        self,
        session: Optional[requests.Session] = None,
        rate_limiter: Optional[DynamicRateLimiter] = None,
        cache_path: Optional[str] = None,
        use_ws: bool = False,
        max_workers: int = MAX_WORKERS,
        trade_max_pages: int = TRADE_MAX_PAGES,
        trade_fetch_count: int = TRADE_FETCH_COUNT,
        clock_fn=None,
    ):
        self.session = session or requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": f"CoinScanner/{VERSION}"})
        self.rl = rate_limiter or DynamicRateLimiter()
        self.cache_path = cache_path
        self.use_ws = use_ws
        self.max_workers = max(1, max_workers)
        self.trade_max_pages = max(1, trade_max_pages)
        self.trade_fetch_count = max(1, min(500, trade_fetch_count))
        self._now_epoch = clock_fn or time.time
        self.candle_cache: Dict[str, Dict[str, List[dict]]] = load_candle_cache(cache_path) if cache_path else {}

    def fetch_all_krw_markets(self) -> List[dict]:
        """Fetch EVERY KRW market dynamically (new listings & delistings automatically reflected)."""
        data, err = self.rl.get_json(
            self.session,
            f"{UPBIT_REST_BASE}/market/all",
            params={"isDetails": "true"},
            group="market",
        )
        if err or not isinstance(data, list):
            raise RuntimeError(f"Failed to fetch KRW market list: {err}")
        return [m for m in data if isinstance(m, dict) and str(m.get("market", "")).startswith("KRW-")]

    def fetch_tickers_batch(self, market_codes: List[str]) -> Dict[str, dict]:
        result: Dict[str, dict] = {}
        for batch in chunked(market_codes, TICKER_BATCH_SIZE):
            data, err = self.rl.get_json(
                self.session,
                f"{UPBIT_REST_BASE}/ticker",
                params={"markets": ",".join(batch)},
                group="ticker",
            )
            if isinstance(data, list):
                for item in data:
                    code = item.get("market")
                    if code:
                        result[code] = item
        return result

    def fetch_orderbooks_batch(self, market_codes: List[str]) -> Dict[str, dict]:
        result: Dict[str, dict] = {}
        for batch in chunked(market_codes, ORDERBOOK_BATCH_SIZE):
            data, err = self.rl.get_json(
                self.session,
                f"{UPBIT_REST_BASE}/orderbook",
                params={"markets": ",".join(batch)},
                group="orderbook",
            )
            if isinstance(data, list):
                for item in data:
                    code = item.get("market")
                    if code:
                        result[code] = item
        return result

    def _compute_incremental_count(
        self,
        cached_candles: List[dict],
        interval_sec: int,
        target_count: int,
        now_utc: datetime,
    ) -> int:
        if not cached_candles or len(cached_candles) < target_count - 5:
            return target_count
        last_ts_str = cached_candles[-1].get("t")
        if not last_ts_str:
            return target_count
        try:
            last_dt = datetime.fromisoformat(last_ts_str).replace(tzinfo=timezone.utc)
        except ValueError:
            return target_count
        elapsed = max(0.0, (now_utc - last_dt).total_seconds())
        needed = int(elapsed // interval_sec) + 3
        if needed >= target_count:
            return target_count
        return max(3, min(target_count, needed))

    def fetch_market_candles(
        self,
        market: str,
        now_utc: datetime,
    ) -> Tuple[Dict[str, List[dict]], Dict[str, dict]]:
        """Phase 1 per-market: Fetch all 7 timeframes (120 candles each) using incremental cache."""
        charts: Dict[str, List[dict]] = {}
        tf_meta: Dict[str, dict] = {}
        cached_m = self.candle_cache.get(market, {})

        for tf in TIMEFRAMES:
            key = tf["key"]
            target_count = tf["count"]
            cached_list = cached_m.get(key, [])
            req_count = self._compute_incremental_count(
                cached_list, tf["interval_sec"], target_count, now_utc
            )

            raw, err = self.rl.get_json(
                self.session,
                f"{UPBIT_REST_BASE}/{tf['endpoint']}",
                params={"market": market, "count": req_count},
                group="candles",
            )
            if err or not isinstance(raw, list):
                charts[key] = []
                tf_meta[key] = {
                    "ok": False,
                    "full_120": False,
                    "count": 0,
                    "expected": target_count,
                    "incremental_req": req_count,
                    "cache_used": False,
                    "error": err or "invalid_response",
                    "reason": "fetch_failed",
                }
                continue

            merged_raw = (cached_list if req_count < target_count else []) + raw
            cleaned, val_stats = dedupe_and_validate_candles(merged_raw)
            if len(cleaned) > target_count:
                cleaned = cleaned[-target_count:]

            charts[key] = cleaned
            tf_meta[key] = {
                "ok": len(cleaned) > 0,
                "full_120": len(cleaned) == target_count,
                "count": len(cleaned),
                "expected": target_count,
                "incremental_req": req_count,
                "cache_used": req_count < target_count,
                "duplicates_removed": val_stats["duplicates_removed"],
                "invalid_removed": val_stats["invalid_removed"],
                "reason": (
                    "insufficient_candles_new_listing_or_low_activity"
                    if (0 < len(cleaned) < target_count)
                    else ("no_candles" if len(cleaned) == 0 else "ok")
                ),
            }

        return charts, tf_meta

    def fetch_market_trades(
        self,
        market: str,
        ref_epoch_ms: int,
        ws_ticks: Optional[List[dict]] = None,
    ) -> Tuple[dict, bool, Optional[str]]:
        """Phase 2 per-market: Fetch recent trades with 500-tick pagination (up to trade_max_pages)
        and continuously bridge with optional WS live ticks to cover full 30m window without gaps.
        Any mid-pagination API failure or 30m coverage shortfall marks completeness INCOMPLETE.
        """
        rest_ticks: List[dict] = []
        ws_ticks = ws_ticks or []
        ws_timestamps = [
            int(t.get("timestamp") or t.get("trade_timestamp"))
            for t in ws_ticks
            if (t.get("timestamp") or t.get("trade_timestamp")) is not None
        ]
        ws_oldest = min(ws_timestamps) if ws_timestamps else None
        ws_newest = max(ws_timestamps) if ws_timestamps else None

        cursor: Optional[str] = None
        cutoff_30m = ref_epoch_ms - 30 * 60 * 1000
        mid_api_err: Optional[str] = None
        pages_fetched = 0
        truncated = False

        for page in range(self.trade_max_pages):
            params: Dict[str, Any] = {"market": market, "count": self.trade_fetch_count}
            if cursor:
                params["cursor"] = cursor
            data, err = self.rl.get_json(
                self.session,
                f"{UPBIT_REST_BASE}/trades/ticks",
                params=params,
                group="trades",
            )
            if err or not isinstance(data, list):
                mid_api_err = err or "invalid_trades_response"
                break
            pages_fetched += 1
            if not data:
                break
            rest_ticks.extend(data)
            oldest_in_page = data[-1].get("timestamp")
            next_cursor = str(data[-1].get("sequential_id")) if data[-1].get("sequential_id") is not None else None

            if oldest_in_page is not None:
                oldest_int = int(oldest_in_page)
                if oldest_int <= cutoff_30m:
                    break
                # Continuous WS bridge: if REST overlaps WS and WS already reaches past 30m cutoff, stop early
                if ws_newest is not None and ws_oldest is not None and oldest_int <= ws_newest and ws_oldest <= cutoff_30m:
                    break

            if len(data) < self.trade_fetch_count or not next_cursor:
                break
            if page == self.trade_max_pages - 1:
                truncated = True
            cursor = next_cursor

        combined = rest_ticks + ws_ticks
        analyzed = analyze_trades(
            combined,
            ref_epoch_ms=ref_epoch_ms,
            raw_limit=RAW_TRADES_JSON_LIMIT,
            partial_api_failure=bool(mid_api_err),
            truncated_by_page_limit=truncated,
            pages_fetched=pages_fetched,
            ws_trades_merged=len(ws_ticks),
            rest_trades_fetched=len(rest_ticks),
        )
        trades_complete = (analyzed.get("data_completeness") == "COMPLETE") and (mid_api_err is None)
        return analyzed, trades_complete, mid_api_err

    def _collect_candles_single(self, market_code: str, now_utc: datetime) -> dict:
        charts, tf_meta = self.fetch_market_candles(market_code, now_utc)
        done_ep = self._now_epoch()
        return {
            "market": market_code,
            "candles_collected_utc": datetime.fromtimestamp(done_ep, tz=timezone.utc).isoformat(),
            "candles_collected_epoch": done_ep,
            "charts": charts,
            "tf_meta": tf_meta,
        }

    def _collect_trades_single(self, market_code: str, ws_collector: Optional[UpbitWebSocketCollector]) -> dict:
        ref_ep = self._now_epoch()
        ref_ms = int(ref_ep * 1000)
        ws_ticks = ws_collector.get_trades_for_market(market_code) if ws_collector else []
        trades_data, trades_complete, trades_err = self.fetch_market_trades(
            market_code, ref_ms, ws_ticks=ws_ticks
        )
        done_ep = self._now_epoch()
        return {
            "market": market_code,
            "trades_collected_utc": datetime.fromtimestamp(done_ep, tz=timezone.utc).isoformat(),
            "trades_collected_epoch": done_ep,
            "trades": trades_data,
            "trades_complete": trades_complete,
            "trades_err": trades_err,
        }

    def collect_all(self) -> dict:
        started_epoch = self._now_epoch()
        started_utc = datetime.fromtimestamp(started_epoch, tz=timezone.utc)

        # Step 1: Discover ALL KRW markets dynamically (zero limits, zero filtering)
        krw_markets = self.fetch_all_krw_markets()
        market_codes = [m["market"] for m in krw_markets]
        market_info_map = {m["market"]: m for m in krw_markets}

        ws_collector: Optional[UpbitWebSocketCollector] = None
        if self.use_ws:
            ws_collector = UpbitWebSocketCollector(market_codes)
            ws_collector.start()

        initial_orderbooks: Dict[str, dict] = self.fetch_orderbooks_batch(market_codes)

        # Step 2 (Phase 1): Collect 7-timeframe candles for ALL markets
        candle_results: Dict[str, dict] = {}
        ban_aborted = False
        ban_message = None

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = {
                executor.submit(self._collect_candles_single, code, started_utc): code
                for code in market_codes
            }
            for fut in as_completed(futures):
                code = futures[fut]
                try:
                    candle_results[code] = fut.result()
                except UpbitBanError as exc:
                    ban_aborted = True
                    ban_message = str(exc)
                    for pending in futures:
                        pending.cancel()
                    break
                except Exception as exc:
                    ep = self._now_epoch()
                    candle_results[code] = {
                        "market": code,
                        "candles_collected_utc": datetime.fromtimestamp(ep, tz=timezone.utc).isoformat(),
                        "candles_collected_epoch": ep,
                        "charts": {},
                        "tf_meta": {},
                        "error": str(exc),
                    }

        # Step 3 (Phase 2): Synchronized refresh AFTER all candles finish
        phase2_started_epoch = self._now_epoch()
        phase2_started_utc = datetime.fromtimestamp(phase2_started_epoch, tz=timezone.utc)
        trade_results: Dict[str, dict] = {}
        final_tickers: Dict[str, dict] = {}
        final_orderbooks: Dict[str, dict] = {}

        if not ban_aborted:
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                tfutures = {
                    executor.submit(self._collect_trades_single, code, ws_collector): code
                    for code in market_codes
                }
                for fut in as_completed(tfutures):
                    code = tfutures[fut]
                    try:
                        trade_results[code] = fut.result()
                    except UpbitBanError as exc:
                        ban_aborted = True
                        ban_message = str(exc)
                        for pending in tfutures:
                            pending.cancel()
                        break
                    except Exception as exc:
                        ep = self._now_epoch()
                        trade_results[code] = {
                            "market": code,
                            "trades_collected_utc": datetime.fromtimestamp(ep, tz=timezone.utc).isoformat(),
                            "trades_collected_epoch": ep,
                            "trades": analyze_trades([], int(ep * 1000), RAW_TRADES_JSON_LIMIT, partial_api_failure=True),
                            "trades_complete": False,
                            "trades_err": str(exc),
                        }

        if not ban_aborted:
            try:
                final_tickers = self.fetch_tickers_batch(market_codes)
                final_orderbooks = self.fetch_orderbooks_batch(market_codes)
            except UpbitBanError as exc:
                ban_aborted = True
                ban_message = str(exc)

        if ws_collector is not None:
            ws_collector.stop()
            if not initial_orderbooks:
                initial_orderbooks = ws_collector.get_initial_orderbooks()

        completed_epoch = self._now_epoch()
        completed_utc = datetime.fromtimestamp(completed_epoch, tz=timezone.utc)

        # Step 4: Assemble per-market records & strict integrity / staleness classification
        markets_out: List[dict] = []
        status_counts = {"OK": 0, "PARTIAL": 0, "FAILED": 0}
        tf_success_counts = {tf["key"]: 0 for tf in TIMEFRAMES}
        tf_full120_counts = {tf["key"]: 0 for tf in TIMEFRAMES}
        orderbook_ok_count = 0
        trades_complete_count = 0
        trades_any_count = 0
        stale_markets: List[str] = []

        oldest_candles_age = 0.0
        oldest_trades_age = 0.0
        oldest_ticker_age = 0.0
        oldest_orderbook_age = 0.0
        oldest_data_age_sec = 0.0

        updated_cache: Dict[str, Dict[str, List[dict]]] = {}

        for code in market_codes:
            info = market_info_map[code]
            c_res = candle_results.get(code)
            t_res = trade_results.get(code)
            tk = final_tickers.get(code)
            ob_raw = final_orderbooks.get(code)
            prev_ob = initial_orderbooks.get(code)

            issues: List[str] = []
            stale_reasons: List[str] = []

            market_event = info.get("market_event") or {}
            warning_flag = bool(market_event.get("warning")) or (info.get("market_warning") == "CAUTION")
            caution_details = market_event.get("caution") or {}
            risk_status = {
                "is_major": code in MAJOR_MARKETS,
                "is_warning": warning_flag,
                "market_warning": info.get("market_warning") or ("CAUTION" if warning_flag else "NONE"),
                "caution_details": caution_details,
            }

            ticker_obj = None
            ticker_ts_ms = None
            if tk:
                tp = clean_float(tk.get("trade_price"), allow_zero=False, allow_negative=False)
                if tp is not None:
                    ticker_ts_ms = tk.get("timestamp")
                    ticker_obj = {
                        "trade_price": tp,
                        "opening_price": clean_float(tk.get("opening_price"), allow_zero=False, allow_negative=False),
                        "high_price": clean_float(tk.get("high_price"), allow_zero=False, allow_negative=False),
                        "low_price": clean_float(tk.get("low_price"), allow_zero=False, allow_negative=False),
                        "prev_closing_price": clean_float(tk.get("prev_closing_price"), allow_zero=False, allow_negative=False),
                        "signed_change_rate": round_opt(tk.get("signed_change_rate"), 6),
                        "signed_change_rate_pct": round_opt(
                            clean_float(tk.get("signed_change_rate")) * 100.0
                            if clean_float(tk.get("signed_change_rate")) is not None else None,
                            3,
                        ),
                        "signed_change_price": clean_float(tk.get("signed_change_price")),
                        "acc_trade_volume_24h": round_opt(tk.get("acc_trade_volume_24h"), 6),
                        "acc_trade_price_24h": round_opt(tk.get("acc_trade_price_24h"), 2),
                        "highest_52_week_price": clean_float(tk.get("highest_52_week_price"), allow_zero=False, allow_negative=False),
                        "highest_52_week_date": tk.get("highest_52_week_date"),
                        "lowest_52_week_price": clean_float(tk.get("lowest_52_week_price"), allow_zero=False, allow_negative=False),
                        "lowest_52_week_date": tk.get("lowest_52_week_date"),
                        "timestamp_ms": ticker_ts_ms,
                    }
                else:
                    issues.append("invalid_ticker_price")
            else:
                issues.append("missing_ticker")

            ob_valid, ob_err = validate_orderbook(ob_raw)
            orderbook_obj = None
            ob_ts_ms = ob_raw.get("timestamp") if isinstance(ob_raw, dict) else None
            ticker_ob_skew = None
            if ticker_ts_ms and ob_ts_ms:
                ticker_ob_skew = round(abs(ticker_ts_ms - ob_ts_ms) / 1000.0, 2)

            if ob_valid and ob_raw:
                if ticker_ob_skew is not None and ticker_ob_skew > MAX_TICKER_ORDERBOOK_SKEW_SEC:
                    issues.append(f"stale_orderbook_skew_{ticker_ob_skew}s")
                    stale_reasons.append(f"ticker_orderbook_skew_{ticker_ob_skew}s")
                else:
                    orderbook_obj = analyze_orderbook(ob_raw, prev_ob=prev_ob)
                    orderbook_ok_count += 1
            else:
                issues.append(ob_err or "missing_orderbook")

            charts = (c_res or {}).get("charts") or {}
            tf_meta = (c_res or {}).get("tf_meta") or {}
            indicators = {}
            intraday_high = ticker_obj["high_price"] if ticker_obj else None

            any_tf_failed = False
            any_tf_short = False
            for tf in TIMEFRAMES:
                k = tf["key"]
                c_list = charts.get(k) or []
                m_info = tf_meta.get(k) or {"ok": False, "full_120": False, "count": 0, "expected": tf["count"], "reason": "not_collected"}
                if m_info.get("ok"):
                    tf_success_counts[k] += 1
                else:
                    any_tf_failed = True
                    issues.append(f"chart_{k}_missing")
                if m_info.get("full_120"):
                    tf_full120_counts[k] += 1
                elif m_info.get("ok"):
                    any_tf_short = True
                    issues.append(f"chart_{k}_short_{m_info.get('count')}_of_{tf['count']}_{m_info.get('reason')}")
                indicators[k] = compute_indicators_for_timeframe(c_list, intraday_high=intraday_high)

            if charts:
                updated_cache[code] = {k: v for k, v in charts.items() if v}

            trades_obj = (t_res or {}).get("trades")
            trades_complete = bool(t_res and t_res.get("trades_complete"))
            if trades_obj and trades_obj.get("collected_count", 0) > 0:
                trades_any_count += 1
            if trades_complete:
                trades_complete_count += 1
            else:
                if t_res and t_res.get("trades_err"):
                    issues.append(f"trades_mid_api_error:{t_res.get('trades_err')}")
                elif trades_obj and trades_obj.get("truncated_by_page_limit"):
                    issues.append("trades_30m_truncated_by_page_limit")
                else:
                    issues.append("trades_30m_coverage_incomplete")

            candles_ep = (c_res or {}).get("candles_collected_epoch")
            trades_ep = (t_res or {}).get("trades_collected_epoch")
            candles_age = round(max(0.0, completed_epoch - candles_ep), 2) if candles_ep else None
            trades_age = round(max(0.0, completed_epoch - trades_ep), 2) if trades_ep else None
            ticker_age = round(max(0.0, completed_epoch - (ticker_ts_ms / 1000.0)), 2) if ticker_ts_ms else None
            orderbook_age = round(max(0.0, completed_epoch - (ob_ts_ms / 1000.0)), 2) if ob_ts_ms else None

            trade_ticker_skew = None
            if trades_ep and ticker_ts_ms:
                trade_ticker_skew = round(abs(trades_ep - (ticker_ts_ms / 1000.0)), 2)

            if ticker_age is not None and ticker_age > MAX_STALE_TICKER_AGE_SEC:
                stale_reasons.append(f"ticker_age_{ticker_age}s")
            if orderbook_age is not None and orderbook_age > MAX_STALE_ORDERBOOK_AGE_SEC:
                stale_reasons.append(f"orderbook_age_{orderbook_age}s")
            if trades_age is not None and trades_age > MAX_STALE_TRADES_AGE_SEC:
                stale_reasons.append(f"trades_age_{trades_age}s")
            if trade_ticker_skew is not None and trade_ticker_skew > MAX_TRADE_TICKER_SKEW_SEC:
                stale_reasons.append(f"trade_ticker_skew_{trade_ticker_skew}s")

            is_stale = len(stale_reasons) > 0
            if is_stale:
                stale_markets.append(code)
                issues.append(f"stale_data:{','.join(stale_reasons)}")

            ages = [a for a in (candles_age, trades_age, ticker_age, orderbook_age) if a is not None]
            max_comp_age = max(ages) if ages else None

            if candles_age is not None and candles_age > oldest_candles_age:
                oldest_candles_age = candles_age
            if trades_age is not None and trades_age > oldest_trades_age:
                oldest_trades_age = trades_age
            if ticker_age is not None and ticker_age > oldest_ticker_age:
                oldest_ticker_age = ticker_age
            if orderbook_age is not None and orderbook_age > oldest_orderbook_age:
                oldest_orderbook_age = orderbook_age
            if max_comp_age is not None and max_comp_age > oldest_data_age_sec:
                oldest_data_age_sec = max_comp_age

            if ticker_obj is None and orderbook_obj is None and not any(charts.values()):
                status = "FAILED"
            elif (
                ticker_obj is None
                or orderbook_obj is None
                or any_tf_failed
                or any_tf_short
                or not trades_complete
                or is_stale
            ):
                status = "PARTIAL"
            else:
                status = "OK"
            status_counts[status] += 1

            markets_out.append({
                "market": code,
                "korean_name": info.get("korean_name"),
                "english_name": info.get("english_name"),
                "status": status,
                "issues": issues,
                "risk_status": risk_status,
                "freshness": {
                    "candles_collected_utc": (c_res or {}).get("candles_collected_utc"),
                    "candles_age_sec": candles_age,
                    "trades_collected_utc": (t_res or {}).get("trades_collected_utc"),
                    "trades_latest_ts_utc": epoch_ms_to_utc_iso((trades_obj or {}).get("newest_trade_ts_ms")),
                    "trades_age_sec": trades_age,
                    "ticker_ts_utc": epoch_ms_to_utc_iso(ticker_ts_ms),
                    "ticker_age_sec": ticker_age,
                    "orderbook_ts_utc": epoch_ms_to_utc_iso(ob_ts_ms),
                    "orderbook_age_sec": orderbook_age,
                    "ticker_orderbook_skew_sec": ticker_ob_skew,
                    "trade_ticker_skew_sec": trade_ticker_skew,
                    "max_component_age_sec": max_comp_age,
                    "data_age_sec": max_comp_age,
                    "is_stale": is_stale,
                    "stale_reasons": stale_reasons,
                },
                "ticker": ticker_obj,
                "orderbook": orderbook_obj,
                "trades": trades_obj,
                "charts": charts,
                "chart_integrity": tf_meta,
                "indicators": indicators,
            })

        if self.cache_path and updated_cache:
            save_candle_cache(self.cache_path, updated_cache)

        total_markets = len(market_codes)
        collected_markets = status_counts["OK"] + status_counts["PARTIAL"]
        tf_success_rates = {
            k: round((cnt / total_markets) * 100.0, 2) if total_markets else 0.0
            for k, cnt in tf_success_counts.items()
        }
        tf_full120_rates = {
            k: round((cnt / total_markets) * 100.0, 2) if total_markets else 0.0
            for k, cnt in tf_full120_counts.items()
        }

        payload = {
            "meta": {
                "version": VERSION,
                "build_tag": BUILD_TAG,
                "schema": "coinscanner-v3.6.1-full-market",
                "variant": "FULL_RAW_ALL_MARKETS",
                "exchange": "UPBIT",
                "quote_currency": "KRW",
                "selection_mode": "AI_EXTERNAL_ONLY",
                "auto_trading_enabled": False,
                "screening_filter_removed": True,
                "top5_limit_removed": True,
                "started_at_utc": started_utc.isoformat(),
                "phase2_started_at_utc": phase2_started_utc.isoformat(),
                "completed_at_utc": completed_utc.isoformat(),
                "duration_sec": round(completed_epoch - started_epoch, 2),
                "phase2_sync_duration_sec": round(completed_epoch - phase2_started_epoch, 2),
                "ban_aborted": ban_aborted,
                "ban_message": ban_message,
            },
            "summary": {
                "total_krw_markets": total_markets,
                "collected_precision_markets": collected_markets,
                "ok_count": status_counts["OK"],
                "partial_count": status_counts["PARTIAL"],
                "failed_count": status_counts["FAILED"],
                "stale_count": len(stale_markets),
                "major_count": sum(1 for m in markets_out if m["risk_status"]["is_major"]),
                "warning_count": sum(1 for m in markets_out if m["risk_status"]["is_warning"]),
            },
            "integrity": {
                "market_coverage_pct": round((collected_markets / total_markets) * 100.0, 2) if total_markets else 0.0,
                "candle_success_rate_pct": tf_success_rates,
                "candle_full_120_rate_pct": tf_full120_rates,
                "orderbook_success_rate_pct": round((orderbook_ok_count / total_markets) * 100.0, 2) if total_markets else 0.0,
                "trades_any_rate_pct": round((trades_any_count / total_markets) * 100.0, 2) if total_markets else 0.0,
                "trades_30m_complete_rate_pct": round((trades_complete_count / total_markets) * 100.0, 2) if total_markets else 0.0,
                "stale_markets": stale_markets,
                "oldest_candles_age_sec": round(oldest_candles_age, 2),
                "oldest_trades_age_sec": round(oldest_trades_age, 2),
                "oldest_ticker_age_sec": round(oldest_ticker_age, 2),
                "oldest_orderbook_age_sec": round(oldest_orderbook_age, 2),
                "oldest_data_age_sec": round(oldest_data_age_sec, 2),
                "api_stats": self.rl.stats,
            },
            "markets": markets_out,
        }
        return sanitize_recursive(payload)


def write_dual_outputs(data: dict, full_out: str, lite_out: str, gzip_copy: bool = False) -> dict:
    """Write both full raw JSON and all-market analysis lite JSON with strict allow_nan=False
    and verify GitHub file size limits.
    """
    os.makedirs(os.path.dirname(os.path.abspath(full_out)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(lite_out)), exist_ok=True)

    full_serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    with open(full_out, "w", encoding="utf-8") as f:
        f.write(full_serialized)

    lite_data = build_lite_payload(data)
    lite_serialized = json.dumps(lite_data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    with open(lite_out, "w", encoding="utf-8") as f:
        f.write(lite_serialized)

    if gzip_copy:
        with gzip.open(full_out + ".gz", "wt", encoding="utf-8") as gz:
            gz.write(full_serialized)
        with gzip.open(lite_out + ".gz", "wt", encoding="utf-8") as gz:
            gz.write(lite_serialized)

    return {
        "full_json": check_github_file_size(full_out),
        "lite_json": check_github_file_size(lite_out),
    }


def main():
    parser = argparse.ArgumentParser(description="CoinScanner v3.6.1 FULL MARKET DATA Collector")
    parser.add_argument("--out", default="docs/data/full_market_data.json", help="Full raw JSON output path")
    parser.add_argument("--lite-out", default="docs/data/full_market_analysis_lite.json", help="All-market analysis lite JSON path")
    parser.add_argument("--cache", default=".cache/candles_cache.json.gz", help="Incremental candle cache path")
    parser.add_argument("--use-ws", action="store_true", help="Stream live trades & orderbooks via Upbit WebSocket during Phase 1")
    parser.add_argument("--workers", type=int, default=MAX_WORKERS, help="Parallel worker count")
    parser.add_argument("--gzip-copy", action="store_true", help="Also emit .json.gz copies")
    args = parser.parse_args()

    collector = FullMarketCollector(
        cache_path=args.cache,
        use_ws=args.use_ws,
        max_workers=args.workers,
    )
    data = collector.collect_all()
    size_report = write_dual_outputs(data, args.out, args.lite_out, gzip_copy=args.gzip_copy)

    s = data["summary"]
    integ = data["integrity"]
    print(f"[CoinScanner {VERSION}] Done in {data['meta']['duration_sec']}s (Phase2 sync: {data['meta']['phase2_sync_duration_sec']}s)")
    print(f"  KRW Markets: {s['total_krw_markets']} | Precision Collected: {s['collected_precision_markets']}")
    print(f"  OK: {s['ok_count']} | PARTIAL: {s['partial_count']} | FAILED: {s['failed_count']} | STALE: {s['stale_count']}")
    print(f"  Orderbook: {integ['orderbook_success_rate_pct']}% | Trades(30m Complete): {integ['trades_30m_complete_rate_pct']}%")
    print(f"  Candles (7 TF): {integ['candle_success_rate_pct']}")
    print(f"  Oldest Age -> Candles: {integ['oldest_candles_age_sec']}s | Trades: {integ['oldest_trades_age_sec']}s | Ticker: {integ['oldest_ticker_age_sec']}s | OB: {integ['oldest_orderbook_age_sec']}s")
    print(f"  Full JSON : {size_report['full_json']['size_mb']} MB (GitHub <100MB safe: {size_report['full_json']['github_pages_safe']})")
    print(f"  Lite JSON : {size_report['lite_json']['size_mb']} MB (GitHub <100MB safe: {size_report['lite_json']['github_pages_safe']})")


if __name__ == "__main__":
    main()
