"""CoinScanner v3.6.1 FULL MARKET DATA - Configuration"""

VERSION = "v3.6.1"
BUILD_TAG = "v3.6.1-FULL-MARKET-FIX"
UPBIT_REST_BASE = "https://api.upbit.com/v1"
UPBIT_WS_URI = "wss://api.upbit.com/websocket/v1"

# Major coins tagged for risk/classification ONLY (NEVER excluded from collection)
MAJOR_MARKETS = {
    "KRW-BTC",
    "KRW-ETH",
    "KRW-XRP",
    "KRW-SOL",
    "KRW-DOGE",
    "KRW-ADA",
    "KRW-TRX",
    "KRW-AVAX",
    "KRW-LINK",
    "KRW-DOT",
    "KRW-SUI",
}

# Required 7 chart timeframes (120 candles each)
TIMEFRAMES = [
    {"key": "1m", "endpoint": "candles/minutes/1", "interval_sec": 60, "count": 120},
    {"key": "3m", "endpoint": "candles/minutes/3", "interval_sec": 180, "count": 120},
    {"key": "5m", "endpoint": "candles/minutes/5", "interval_sec": 300, "count": 120},
    {"key": "15m", "endpoint": "candles/minutes/15", "interval_sec": 900, "count": 120},
    {"key": "30m", "endpoint": "candles/minutes/30", "interval_sec": 1800, "count": 120},
    {"key": "60m", "endpoint": "candles/minutes/60", "interval_sec": 3600, "count": 120},
    {"key": "1d", "endpoint": "candles/days", "interval_sec": 86400, "count": 120},
]

# Trade strength / orderflow windows in minutes
TRADE_WINDOWS_MIN = [1, 3, 5, 15, 30]
REQUIRED_TRADE_COVERAGE_MIN = 30

# Batch & concurrency settings (tuned for Upbit free public API limits)
TICKER_BATCH_SIZE = 100
ORDERBOOK_BATCH_SIZE = 30
MAX_WORKERS = 4  # Bounded concurrency coordinated by shared rate limiter

# Rate limit defaults (dynamically adjusted via Remaining-Req header)
DEFAULT_RPS_BY_GROUP = {
    "market": 9.0,
    "ticker": 9.0,
    "orderbook": 9.0,
    "candles": 8.5,
    "trades": 8.5,
    "default": 8.0,
}

# Retry & safety bounds (NO infinite retries)
MAX_RETRIES = 4
BASE_BACKOFF_SEC = 1.0
MAX_BACKOFF_SEC = 15.0
REQUEST_TIMEOUT_SEC = 12.0

# Orderbook & trade analysis thresholds (v3.6.1: expanded pagination + WS live merge)
WALL_MULTIPLIER = 3.0          # Size >= 3x average level size -> wall
LARGE_TRADE_KRW = 10_000_000   # 1,000만 KRW single trade -> large trade
TRADE_FETCH_COUNT = 500        # Upbit API max ticks per request (upgraded from 200)
TRADE_MAX_PAGES = 20           # Up to 10,000 ticks per coin; stops early once 30m cutoff reached
RAW_TRADES_JSON_LIMIT = 150    # Raw trade ticks retained per coin in full JSON

# Freshness / staleness thresholds (seconds)
MAX_TICKER_ORDERBOOK_SKEW_SEC = 60.0
MAX_TRADE_TICKER_SKEW_SEC = 120.0
MAX_STALE_TICKER_AGE_SEC = 90.0
MAX_STALE_ORDERBOOK_AGE_SEC = 90.0
MAX_STALE_TRADES_AGE_SEC = 180.0

# GitHub file size limits
GITHUB_WARN_FILE_BYTES = 50 * 1024 * 1024    # 50 MB GitHub warning threshold
GITHUB_MAX_FILE_BYTES = 100 * 1024 * 1024    # 100 MB GitHub hard limit
