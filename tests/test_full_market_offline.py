"""CoinScanner v3.6.1 FULL MARKET DATA - Offline Verification Test Suite (unittest).
Tests:
1. Full 310 KRW markets precision collection + dual JSON output + version v3.6.1 check
2. Continuous WS + REST trade bridge (avoids extra REST pages when WS spans past 30m)
3. Incremental candle cache reuse
4. HTTP 418 immediate ban halt
5. Workflow manual-only (no schedule/cron) & no git push bloat
6. docs/app.js strict lexical/syntax verification (no raw newlines in strings, balanced tokens)
"""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT_DIR, "scripts"))

from collect_full_market import FullMarketCollector, write_dual_outputs
from rate_limiter import DynamicRateLimiter, UpbitBanError


class MockResponse:
    def __init__(self, status_code, payload, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {"Remaining-Req": "group=default; min=599; sec=9"}
        self.text = json.dumps(payload) if not isinstance(payload, str) else payload

    def json(self):
        return self._payload


class FastRateLimiter(DynamicRateLimiter):
    def wait_slot(self, group: str):
        with self._lock:
            if self._ban_until > time.time():
                raise UpbitBanError("HTTP 418 active ban", unblock_epoch=self._ban_until)


class MockUpbitSession:
    def __init__(
        self,
        num_markets=310,
        trigger_429_once=False,
        trigger_418=False,
        stale_ob_market=None,
        stale_ticker_market=None,
        short_trade_market=None,
        mid_api_fail_trade_market=None,
        high_freq_trade_market=None,
    ):
        self.headers = {}
        self.num_markets = num_markets
        self.trigger_429_once = trigger_429_once
        self._did_429 = False
        self.trigger_418 = trigger_418
        self.stale_ob_market = stale_ob_market
        self.stale_ticker_market = stale_ticker_market
        self.short_trade_market = short_trade_market
        self.mid_api_fail_trade_market = mid_api_fail_trade_market
        self.high_freq_trade_market = high_freq_trade_market
        self._trade_page_calls = {}

        self.now_epoch = datetime(2026, 12, 31, 8, 0, 0, tzinfo=timezone.utc).timestamp()
        self.now = datetime.fromtimestamp(self.now_epoch, tz=timezone.utc)
        self.now_ms = int(self.now_epoch * 1000)

        self.markets = [
            {"market": "KRW-BTC", "korean_name": "비트코인", "english_name": "Bitcoin", "market_warning": "NONE", "market_event": {"warning": False, "caution": {}}},
            {"market": "KRW-ETH", "korean_name": "이더리움", "english_name": "Ethereum", "market_warning": "NONE", "market_event": {"warning": False, "caution": {}}},
            {"market": "KRW-WARN01", "korean_name": "유의코인", "english_name": "WarnCoin", "market_warning": "CAUTION", "market_event": {"warning": True, "caution": {"PRICE_FLUCTUATIONS": True}}},
            {"market": "KRW-NEW01", "korean_name": "신규상장", "english_name": "NewCoin", "market_warning": "NONE", "market_event": {"warning": False, "caution": {}}},
        ]
        for i in range(5, num_markets + 1):
            self.markets.append({
                "market": f"KRW-C{i:03d}",
                "korean_name": f"코인{i}",
                "english_name": f"Coin{i}",
                "market_warning": "NONE",
                "market_event": {"warning": False, "caution": {}},
            })
        self.markets.append({"market": "BTC-ETH", "korean_name": "이더리움", "english_name": "Ethereum", "market_warning": "NONE"})

    def get(self, url, params=None, timeout=10):
        params = params or {}
        if self.trigger_418 and "candles" in url:
            return MockResponse(418, "IP 차단 60초", headers={"Retry-After": "60"})

        if self.trigger_429_once and not self._did_429 and "candles" in url:
            self._did_429 = True
            return MockResponse(429, {"error": "too_many_requests"}, headers={"Retry-After": "0.01"})

        if url.endswith("/market/all"):
            return MockResponse(200, self.markets)

        if url.endswith("/ticker"):
            codes = params.get("markets", "").split(",")
            out = []
            for idx, c in enumerate(codes):
                base = 1000.0 + idx * 10.0
                ts = self.now_ms - 150_000 if c == self.stale_ticker_market else self.now_ms
                out.append({
                    "market": c,
                    "trade_price": base,
                    "opening_price": base * 0.99,
                    "high_price": base * 1.03,
                    "low_price": base * 0.97,
                    "prev_closing_price": base * 0.985,
                    "signed_change_rate": 0.0152,
                    "signed_change_price": base * 0.015,
                    "acc_trade_volume_24h": 123456.78,
                    "acc_trade_price_24h": base * 123456.78,
                    "highest_52_week_price": base * 1.8,
                    "highest_52_week_date": "2026-05-01",
                    "lowest_52_week_price": base * 0.5,
                    "lowest_52_week_date": "2026-01-15",
                    "timestamp": ts,
                })
            return MockResponse(200, out)

        if url.endswith("/orderbook"):
            codes = params.get("markets", "").split(",")
            out = []
            for idx, c in enumerate(codes):
                base = 1000.0 + idx * 10.0
                ts = self.now_ms - 180_000 if c == self.stale_ob_market else self.now_ms
                units = []
                for lv in range(15):
                    units.append({
                        "ask_price": round(base + (lv + 1) * 1.0, 2),
                        "bid_price": round(base - (lv + 1) * 1.0, 2),
                        "ask_size": 500.0 if lv == 4 else 100.0,
                        "bid_size": 600.0 if lv == 2 else 110.0,
                    })
                out.append({"market": c, "timestamp": ts, "orderbook_units": units})
            return MockResponse(200, out)

        if "/candles/" in url:
            mkt = params.get("market")
            cnt = int(params.get("count", 120))
            if mkt == "KRW-NEW01":
                cnt = min(cnt, 25)
            interval_min = 1440 if url.endswith("/days") else int(url.split("/")[-1])
            candles = []
            for i in range(cnt):
                dt = self.now - timedelta(minutes=interval_min * i)
                p = 1000.0 + (cnt - i) * 0.5
                candles.append({
                    "market": mkt,
                    "candle_date_time_utc": dt.strftime("%Y-%m-%dT%H:%M:%S"),
                    "opening_price": p - 0.3,
                    "high_price": p + 1.0,
                    "low_price": p - 1.0,
                    "trade_price": p,
                    "candle_acc_trade_volume": 50.0 + i,
                    "candle_acc_trade_price": (50.0 + i) * p,
                })
            if candles:
                candles.append(dict(candles[0]))
            return MockResponse(200, candles)

        if url.endswith("/trades/ticks"):
            mkt = params.get("market")
            req_cnt = int(params.get("count", 500))
            page_idx = self._trade_page_calls.get(mkt, 0)
            self._trade_page_calls[mkt] = page_idx + 1

            if mkt == self.mid_api_fail_trade_market:
                if page_idx == 0:
                    ticks = []
                    for i in range(req_cnt):
                        ts = self.now_ms - i * 500
                        ticks.append({
                            "market": mkt,
                            "timestamp": ts,
                            "trade_price": 1000.0,
                            "trade_volume": 10.0,
                            "ask_bid": "BID" if i % 2 == 0 else "ASK",
                            "sequential_id": 900000 - i,
                        })
                    return MockResponse(200, ticks)
                return MockResponse(500, {"error": "internal_server_error"})

            if mkt == self.high_freq_trade_market:
                ticks = []
                start_offset_ms = page_idx * 12 * 60 * 1000
                step_ms = int((12 * 60 * 1000) / req_cnt)
                for i in range(req_cnt):
                    ts = self.now_ms - start_offset_ms - i * step_ms
                    ticks.append({
                        "market": mkt,
                        "timestamp": ts,
                        "trade_price": 50000.0,
                        "trade_volume": 1.0,
                        "ask_bid": "BID" if i % 2 == 0 else "ASK",
                        "sequential_id": 800000 - (page_idx * req_cnt + i),
                    })
                return MockResponse(200, ticks)

            if mkt == self.short_trade_market:
                ticks = []
                for i in range(10):
                    ts = self.now_ms - i * 60 * 1000
                    ticks.append({
                        "market": mkt,
                        "timestamp": ts,
                        "trade_price": 1000.0,
                        "trade_volume": 20.0,
                        "ask_bid": "BID",
                        "sequential_id": 700000 - i,
                    })
                return MockResponse(200, ticks)

            ticks = []
            for i in range(10):
                ts = self.now_ms - i * 4 * 60 * 1000
                ticks.append({
                    "market": mkt,
                    "timestamp": ts,
                    "trade_price": 1000.0 + i,
                    "trade_volume": 15000.0 if i == 0 else 50.0,
                    "ask_bid": "BID" if i % 2 == 0 else "ASK",
                    "sequential_id": 100000 - i,
                })
            return MockResponse(200, ticks)

        return MockResponse(404, {"error": "not_found"})


def lexical_check_js(src: str):
    """Strict JS lexical validator: verifies no unescaped newlines in ' or " strings,
    properly terminated template literals / comments, and balanced (), {}, [].
    """
    i = 0
    n = len(src)
    line = 1
    stack = []
    pairs = {"(": ")", "{": "}", "[": "]"}
    closing = {")": "(", "}": "{", "]": "["}

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""

        if ch == "\n":
            line += 1
            i += 1
            continue

        # Line comment
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and src[i] != "\n":
                i += 1
            continue

        # Block comment
        if ch == "/" and nxt == "*":
            start_line = line
            i += 2
            closed = False
            while i + 1 < n:
                if src[i] == "\n":
                    line += 1
                if src[i] == "*" and src[i + 1] == "/":
                    i += 2
                    closed = True
                    break
                i += 1
            if not closed:
                raise SyntaxError(f"Unterminated block comment at line {start_line}")
            continue

        # Single / double quoted string literals (MUST NOT contain unescaped raw newline)
        if ch in ('"', "'"):
            quote = ch
            start_line = line
            i += 1
            closed = False
            while i < n:
                c = src[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "\n":
                    raise SyntaxError(f"Unterminated string literal ({quote}) with raw newline at line {start_line}")
                if c == quote:
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise SyntaxError(f"Unterminated string literal ({quote}) at line {start_line}")
            continue

        # Template literal (supports multiline and ${...} expressions)
        if ch == "`":
            start_line = line
            i += 1
            closed = False
            while i < n:
                c = src[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "\n":
                    line += 1
                    i += 1
                    continue
                if c == "`":
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise SyntaxError(f"Unterminated template literal at line {start_line}")
            continue

        # Regex literal heuristic (e.g. /[:.]/g)
        if ch == "/":
            prev = src[:i].rstrip()
            if prev and prev[-1] in "(,=:[!&|?{};\n":
                start_line = line
                i += 1
                in_cls = False
                closed = False
                while i < n:
                    c = src[i]
                    if c == "\\":
                        i += 2
                        continue
                    if c == "\n":
                        raise SyntaxError(f"Unterminated regex literal at line {start_line}")
                    if c == "[":
                        in_cls = True
                    elif c == "]":
                        in_cls = False
                    elif c == "/" and not in_cls:
                        i += 1
                        while i < n and src[i].isalpha():
                            i += 1
                        closed = True
                        break
                    i += 1
                if not closed:
                    raise SyntaxError(f"Unterminated regex literal at line {start_line}")
                continue

        if ch in pairs:
            stack.append((ch, line))
        elif ch in closing:
            if not stack or stack[-1][0] != closing[ch]:
                raise SyntaxError(f"Mismatched closing '{ch}' at line {line}")
            stack.pop()

        i += 1

    if stack:
        opener, open_line = stack[-1]
        raise SyntaxError(f"Unclosed '{opener}' from line {open_line}")


class TestCoinScannerV361(unittest.TestCase):
    def test_01_full_310_markets_and_dual_json_output(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = os.path.join(tmpdir, "candles_cache.json.gz")
            full_out = os.path.join(tmpdir, "full_market_data.json")
            lite_out = os.path.join(tmpdir, "full_market_analysis_lite.json")

            sess = MockUpbitSession(
                num_markets=310,
                trigger_429_once=True,
                stale_ob_market="KRW-C010",
                stale_ticker_market="KRW-C011",
                short_trade_market="KRW-C012",
                mid_api_fail_trade_market="KRW-C013",
                high_freq_trade_market="KRW-BTC",
            )
            rl = FastRateLimiter()
            collector = FullMarketCollector(
                session=sess,
                rate_limiter=rl,
                cache_path=cache_path,
                max_workers=4,
                clock_fn=lambda: sess.now_epoch,
            )
            data = collector.collect_all()
            size_report = write_dual_outputs(data, full_out, lite_out)

            self.assertEqual(data["meta"]["version"], "v3.6.1")
            self.assertEqual(data["summary"]["total_krw_markets"], 310)
            self.assertEqual(data["summary"]["collected_precision_markets"], 310)
            self.assertTrue(data["meta"]["top5_limit_removed"])
            self.assertTrue(data["meta"]["screening_filter_removed"])
            self.assertFalse(data["meta"]["auto_trading_enabled"])

            by_code = {m["market"]: m for m in data["markets"]}

            btc = by_code["KRW-BTC"]
            self.assertEqual(btc["status"], "OK")
            self.assertGreaterEqual(btc["trades"]["collected_count"], 1500)
            self.assertEqual(btc["trades"]["data_completeness"], "COMPLETE")
            self.assertTrue(btc["trades"]["windows"]["30m"]["full_window_covered"])

            c12 = by_code["KRW-C012"]
            self.assertEqual(c12["status"], "PARTIAL")
            self.assertEqual(c12["trades"]["data_completeness"], "INCOMPLETE")
            self.assertFalse(c12["trades"]["windows"]["30m"]["full_window_covered"])

            c13 = by_code["KRW-C013"]
            self.assertEqual(c13["status"], "PARTIAL")
            self.assertTrue(c13["trades"]["partial_api_failure"])
            self.assertEqual(c13["trades"]["data_completeness"], "INCOMPLETE")

            c10 = by_code["KRW-C010"]
            self.assertEqual(c10["status"], "PARTIAL")
            self.assertTrue(c10["freshness"]["is_stale"])
            self.assertIsNone(c10["orderbook"])

            c11 = by_code["KRW-C011"]
            self.assertEqual(c11["status"], "PARTIAL")
            self.assertTrue(c11["freshness"]["is_stale"])

            new01 = by_code["KRW-NEW01"]
            self.assertEqual(new01["status"], "PARTIAL")
            self.assertEqual(new01["chart_integrity"]["1m"]["count"], 25)
            self.assertIsNone(new01["indicators"]["1m"]["ma"]["ma120"])

            self.assertTrue(size_report["full_json"]["github_pages_safe"])
            self.assertTrue(size_report["lite_json"]["github_pages_safe"])
            self.assertLess(size_report["lite_json"]["size_bytes"], size_report["full_json"]["size_bytes"])

            with open(lite_out, "r", encoding="utf-8") as f:
                lite = json.load(f)
            self.assertEqual(lite["meta"]["version"], "v3.6.1")
            self.assertEqual(len(lite["markets"]), 310)
            lite_btc = next(m for m in lite["markets"] if m["market"] == "KRW-BTC")
            self.assertIn("imbalance_top5", lite_btc["orderbook"])
            self.assertIn("30m", lite_btc["trades"]["windows"])
            self.assertEqual(set(lite_btc["indicators"].keys()), {"1m", "3m", "5m", "15m", "30m", "60m", "1d"})

    def test_02_ws_rest_continuous_trade_bridge(self):
        sess = MockUpbitSession(num_markets=5, high_freq_trade_market="KRW-BTC")
        collector = FullMarketCollector(session=sess, rate_limiter=FastRateLimiter(), clock_fn=lambda: sess.now_epoch)
        # Provide WS ticks covering -10m to -35m so page 1 REST (-0m to -12m) overlaps WS and stops early
        ws_ticks = [
            {
                "market": "KRW-BTC",
                "timestamp": sess.now_ms - mins * 60 * 1000,
                "trade_price": 50000.0,
                "trade_volume": 2.0,
                "ask_bid": "BID",
                "sequential_id": 600000 - mins,
            }
            for mins in range(10, 36)
        ]
        analyzed, complete, err = collector.fetch_market_trades("KRW-BTC", sess.now_ms, ws_ticks=ws_ticks)
        self.assertIsNone(err)
        self.assertTrue(complete)
        self.assertEqual(analyzed["pages_fetched"], 1)  # Stopped after 1 page thanks to continuous WS bridge
        self.assertEqual(analyzed["ws_trades_merged"], len(ws_ticks))
        self.assertTrue(analyzed["windows"]["30m"]["full_window_covered"])

    def test_03_incremental_candle_cache(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_path = os.path.join(tmpdir, "candles_cache.json.gz")
            sess1 = MockUpbitSession(num_markets=10)
            c1 = FullMarketCollector(session=sess1, rate_limiter=FastRateLimiter(), cache_path=cache_path, max_workers=2, clock_fn=lambda: sess1.now_epoch)
            c1.collect_all()

            sess2 = MockUpbitSession(num_markets=10)
            c2 = FullMarketCollector(session=sess2, rate_limiter=FastRateLimiter(), cache_path=cache_path, max_workers=2, clock_fn=lambda: sess2.now_epoch)
            data2 = c2.collect_all()
            btc2 = next(m for m in data2["markets"] if m["market"] == "KRW-BTC")
            self.assertTrue(btc2["chart_integrity"]["1d"]["cache_used"])
            self.assertLess(btc2["chart_integrity"]["1d"]["incremental_req"], 120)

    def test_04_http_418_immediate_halt(self):
        sess = MockUpbitSession(num_markets=10, trigger_418=True)
        rl = FastRateLimiter()
        collector = FullMarketCollector(session=sess, rate_limiter=rl, max_workers=2, clock_fn=lambda: sess.now_epoch)
        data = collector.collect_all()
        self.assertTrue(data["meta"]["ban_aborted"])
        self.assertGreaterEqual(data["integrity"]["api_stats"]["http_418_count"], 1)

    def test_05_workflow_manual_only_and_no_git_commit_bloat(self):
        wf_path = os.path.join(ROOT_DIR, ".github", "workflows", "collect-full-market.yml")
        with open(wf_path, "r", encoding="utf-8") as f:
            wf = f.read()
        self.assertIn("workflow_dispatch:", wf)
        self.assertNotIn("schedule:", wf)
        self.assertNotIn("cron:", wf)
        self.assertIn("node --check docs/app.js", wf)
        self.assertNotIn("git push", wf)

    def test_06_app_js_strict_lexical_syntax_check(self):
        js_path = os.path.join(ROOT_DIR, "docs", "app.js")
        with open(js_path, "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn('const APP_VERSION = "v3.6.1";', src)
        self.assertIn('.join("\\n");', src)
        self.assertNotIn('.join("\n");', src)
        lexical_check_js(src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
