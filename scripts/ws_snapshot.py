"""Upbit public WebSocket collector (free, no API key required).
Streams live trades, orderbooks, and tickers during Phase 1 across all KRW markets
and seamlessly merges into Phase 2 trade coverage to minimize REST pagination overhead.
"""

import asyncio
import json
import threading
import uuid
from collections import defaultdict, deque
from typing import Dict, List, Tuple

try:
    import websockets
except ImportError:
    websockets = None

from config import UPBIT_WS_URI


class UpbitWebSocketCollector:
    """Thread-safe background Upbit public WebSocket collector."""

    def __init__(self, markets: List[str], max_trades_per_market: int = 10000):
        self.markets = list(markets)
        self.max_trades_per_market = max_trades_per_market
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None
        self._initial_orderbooks: Dict[str, dict] = {}
        self._latest_orderbooks: Dict[str, dict] = {}
        self._latest_tickers: Dict[str, dict] = {}
        self._trades: Dict[str, deque] = defaultdict(lambda: deque(maxlen=max_trades_per_market))
        self.connected = False
        self.error: str = ""

    def start(self):
        if websockets is None or not self.markets:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self, timeout_sec: float = 3.0):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout_sec)

    def _run_loop(self):
        try:
            asyncio.run(self._stream())
        except Exception as exc:
            self.error = str(exc)

    async def _stream(self):
        payload = [
            {"ticket": f"coinscanner-v361-{uuid.uuid4().hex[:8]}"},
            {"type": "trade", "codes": self.markets},
            {"type": "orderbook", "codes": self.markets},
            {"type": "ticker", "codes": self.markets},
        ]
        try:
            async with websockets.connect(UPBIT_WS_URI, max_size=32 * 1024 * 1024) as ws:
                self.connected = True
                await ws.send(json.dumps(payload))
                while not self._stop_event.is_set():
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue
                    msg = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
                    code = msg.get("code")
                    mtype = msg.get("type")
                    if not code:
                        continue
                    with self._lock:
                        if mtype == "trade":
                            self._trades[code].append({
                                "market": code,
                                "timestamp": msg.get("trade_timestamp") or msg.get("timestamp"),
                                "trade_price": msg.get("trade_price"),
                                "trade_volume": msg.get("trade_volume"),
                                "ask_bid": msg.get("ask_bid"),
                                "sequential_id": msg.get("sequential_id"),
                            })
                        elif mtype == "orderbook":
                            if code not in self._initial_orderbooks:
                                self._initial_orderbooks[code] = msg
                            self._latest_orderbooks[code] = msg
                        elif mtype == "ticker":
                            self._latest_tickers[code] = msg
        except Exception as exc:
            self.error = str(exc)

    def get_initial_orderbooks(self) -> Dict[str, dict]:
        with self._lock:
            return dict(self._initial_orderbooks)

    def get_trades_for_market(self, market: str) -> List[dict]:
        with self._lock:
            return list(self._trades.get(market, []))


async def _collect_ws_snapshot_async(
    markets: List[str],
    timeout_sec: float = 8.0,
) -> Tuple[Dict[str, dict], Dict[str, dict]]:
    orderbooks: Dict[str, dict] = {}
    tickers: Dict[str, dict] = {}
    if websockets is None or not markets:
        return tickers, orderbooks

    payload = [
        {"ticket": f"coinscanner-v361-snap-{uuid.uuid4().hex[:8]}"},
        {"type": "ticker", "codes": markets, "isOnlySnapshot": True},
        {"type": "orderbook", "codes": markets, "isOnlySnapshot": True},
    ]

    try:
        async with websockets.connect(UPBIT_WS_URI, max_size=32 * 1024 * 1024) as ws:
            await ws.send(json.dumps(payload))
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout_sec
            while loop.time() < deadline:
                if len(tickers) >= len(markets) and len(orderbooks) >= len(markets):
                    break
                remaining = max(0.1, deadline - loop.time())
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                except asyncio.TimeoutError:
                    break
                msg = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
                code = msg.get("code")
                mtype = msg.get("type")
                if not code:
                    continue
                if mtype == "ticker":
                    tickers[code] = msg
                elif mtype == "orderbook":
                    orderbooks[code] = msg
    except Exception:
        pass

    return tickers, orderbooks


def fetch_ws_snapshot(markets: List[str], timeout_sec: float = 8.0) -> Tuple[Dict[str, dict], Dict[str, dict]]:
    if websockets is None or not markets:
        return {}, {}
    try:
        return asyncio.run(_collect_ws_snapshot_async(markets, timeout_sec=timeout_sec))
    except Exception:
        return {}, {}
