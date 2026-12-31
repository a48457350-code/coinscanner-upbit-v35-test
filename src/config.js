export const APP_VERSION = "3.5.0";
export const UPBIT_API_BASE = "https://api.upbit.com/v1";

export const DEFAULT_EXCLUDED_SYMBOLS = [
  "BTC", "ETH", "XRP", "SOL", "DOGE",
  "ENA", "NEAR", "BIO"
];

export const SCREENING_RULES = {
  maxStaleMs: 180000,               // 3분 이상 오래된 시세 제외
  minTradeValue24hKrw: 500_000_000, // 24시간 거래대금 5억원 미만 제외
  max24hChangeRate: 0.18,           // +18% 이상 급등 추격 구간 제외
  min24hChangeRate: -0.15,          // -15% 이하 급락 구간 제외
  screenTopN: 15,                   // 1차 선별 후보 15종목
  deepTargetValidCount: 5           // 정밀 분석 목표 유효 종목 수 5개 (부족 시 다음 후보 추가)
};

export const TRADE_FLOW_CONFIG = {
  pageSize: 200,
  deepScanMaxPages: 8,              // 최대 1,600건 (30분 범위 커버 시도, Cloudflare 50 subrequest 한도 준수)
  targetWindowMs: 30 * 60 * 1000,   // 30분(1,800초)
  windowsSec: [60, 180, 300, 900, 1800] // 1·3·5·15·30분
};

export const CANDLE_TIMEFRAMES = {
  minutes: [1, 3, 5, 15, 30, 60],
  fetchCount: 120,                  // 최소 120개 수집
  compactExportCount: 120            // 복사 시 토큰 절약용 최근 20봉
};

export const API_POLICY = {
  timeoutMs: 8000,
  maxRetries: 3,
  baseRetryDelayMs: 350,
  minRequestIntervalMs: 110,        // 업비트 공개 API 초당 호출 제한 준수 (~9 req/s)
  cacheTtlMs: {
    markets: 60_000,
    tickers: 3_000,
    orderbook: 1_500,
    candles: 10_000,
    trades: 2_000
  }
};
