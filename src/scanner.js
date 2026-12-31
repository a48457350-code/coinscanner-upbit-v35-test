import { DEFAULT_EXCLUDED_SYMBOLS, SCREENING_RULES, TRADE_FLOW_CONFIG, CANDLE_TIMEFRAMES, APP_VERSION } from "./config.js";
import { analyzeCandles, computeTradeFlow, analyzeOrderbook, compareOrderbookDelta } from "./indicators.js";

/**
 * v3.4: computeTradePlan() 완전 제거.
 * 프로그램은 진입가·손절가·익절가를 임의로 산출하거나 확정하지 않으며,
 * 오직 실시간 데이터 수집·검증·지표 계산만 수행하여 AI(Gemini/ChatGPT)에 전달한다.
 */

export function createUniverseSnapshot(allMarkets, {
  excludeSymbols = DEFAULT_EXCLUDED_SYMBOLS,
  excludeCaution = true,
  nowMs = Date.now()
} = {}) {
  const excludedSet = new Set(excludeSymbols.map((s) => s.toUpperCase()));
  const krwMarkets = [];
  const excluded = [];
  const seen = new Set();

  for (const m of allMarkets || []) {
    if (!m?.market || !m.market.startsWith("KRW-")) continue;
    if (seen.has(m.market)) continue;
    seen.add(m.market);

    const symbol = m.market.replace("KRW-", "").toUpperCase();
    const isCaution = m.market_warning === "CAUTION" || m.market_event?.warning === true || Object.values(m.market_event?.caution || {}).some(v => v === true);

    if (excludedSet.has(symbol)) {
      excluded.push({ market: m.market, reason: "excluded_symbol" });
      continue;
    }
    if (excludeCaution && isCaution) {
      excluded.push({ market: m.market, reason: "market_warning_caution" });
      continue;
    }

    krwMarkets.push({
      market: m.market,
      symbol,
      korean_name: m.korean_name || symbol,
      english_name: m.english_name || symbol
    });
  }

  krwMarkets.sort((a, b) => a.market.localeCompare(b.market));

  return {
    scanId: `scan-${nowMs.toString(36)}`,
    snapshotAt: new Date(nowMs).toISOString(),
    totalKrwCount: krwMarkets.length + excluded.length,
    excludedCount: excluded.length,
    excluded,
    markets: krwMarkets
  };
}

/**
 * 3. 전체 원화마켓 시세 수집 및 1차 후보 15종목 선별
 */
export async function screenUniverseByTickers(client, {
  excludeSymbols = DEFAULT_EXCLUDED_SYMBOLS,
  topN = SCREENING_RULES.screenTopN,
  nowMs = Date.now()
} = {}) {
  const allMarkets = await client.getMarkets(true);
  const snapshot = createUniverseSnapshot(allMarkets, { excludeSymbols, nowMs });
  const codes = [...new Set(allMarkets.filter(m => m.market?.startsWith("KRW-")).map(m => m.market))];
  const tickers = await client.getTickers(codes);
  const tickerMap = new Map(tickers.map((t) => [t.market, t]));
  const completedMs = Date.now();

  const screened = [];
  const filteredOut = [];
  const missingTickers = [];

  for (const mInfo of snapshot.markets) {
    const t = tickerMap.get(mInfo.market);
    if (!t || !(Number(t.trade_price) > 0)) {
      missingTickers.push(mInfo.market);
      continue;
    }

    const ageMs = completedMs - Number(t.trade_timestamp || t.timestamp || 0);
    const acc24h = Number(t.acc_trade_price_24h || 0);
    const changeRate = Number(t.signed_change_rate || 0);
    const high = Number(t.high_price || 0);
    const low = Number(t.low_price || 0);
    const price = Number(t.trade_price);
    const posInRange = high > low ? (price - low) / (high - low) : 0.5;

    const rejectReasons = [];
    if (!Number.isFinite(ageMs) || ageMs > SCREENING_RULES.maxStaleMs) rejectReasons.push("stale_price");
    if (acc24h < SCREENING_RULES.minTradeValue24hKrw) rejectReasons.push("low_24h_volume");
    if (changeRate >= SCREENING_RULES.max24hChangeRate) rejectReasons.push("high_chase_overextended");
    if (changeRate <= SCREENING_RULES.min24hChangeRate) rejectReasons.push("falling_knife");

    if (rejectReasons.length > 0) {
      filteredOut.push({ market: mInfo.market, reasons: rejectReasons });
      continue;
    }

    const volScore = Math.log10(Math.max(1, acc24h)) * 10;
    const flowScore = changeRate > 0 && changeRate < 0.12 ? (changeRate * 250) : (changeRate >= 0.12 ? 10 : Math.max(-10, changeRate * 100));
    const positionBonus = posInRange >= 0.35 && posInRange <= 0.85 ? 10 : 0;
    const screenScore = Number((volScore + flowScore + positionBonus).toFixed(2));

    screened.push({
      market: mInfo.market,
      symbol: mInfo.symbol,
      koreanName: mInfo.korean_name,
      price,
      accTradePrice24h: Math.round(acc24h),
      signedChangeRatePct: Number((changeRate * 100).toFixed(2)),
      dataAgeSec: Math.round(ageMs / 1000),
      screenScore,
      rawTicker: {
        trade_price: price,
        opening_price: Number(t.opening_price),
        high_price: high,
        low_price: low,
        prev_closing_price: Number(t.prev_closing_price),
        acc_trade_price_24h: Math.round(acc24h),
        trade_timestamp: Number(t.trade_timestamp || t.timestamp)
      }
    });
  }

  screened.sort((a, b) => b.screenScore - a.screenScore);

  return {
    version: APP_VERSION,
    scanId: snapshot.scanId,
    collectedAt: new Date(completedMs).toISOString(),
    allMarketTickers: tickers, marketMetadata: allMarkets.filter(m => m.market?.startsWith("KRW-")),
    audit: {
      totalKrwUniverseCount: snapshot.totalKrwCount,
      eligibleUniverseCount: snapshot.markets.length,
      excludedCount: snapshot.excludedCount,
      tickerReceivedCount: tickers.length,
      universeMissingTickers: codes.filter(m => !tickerMap.has(m)),
      missingTickerCount: missingTickers.length,
      missingTickers,
      screenPassedCount: screened.length,
      screenFilteredOutCount: filteredOut.length
    },
    candidates: screened.slice(0, Math.min(30, Math.max(1, topN)))
  };
}

/**
 * 8. 데이터 무결성 독립 검증 (오래된 시세, 빈 체결, 불완전 수급, 호가 실패, 분봉 부족 차단)
 */
export function validateDataIntegrity({
  ticker,
  orderbookAnalysis,
  flow,
  candlesByTf,
  nowMs = Date.now()
}) {
  const reasons = [];

  if (!ticker || !(Number(ticker.trade_price) > 0)) {
    reasons.push("missing_or_invalid_ticker");
  } else {
    const ageMs = nowMs - Number(ticker.trade_timestamp || ticker.timestamp || 0);
    if (!Number.isFinite(ageMs) || ageMs > SCREENING_RULES.maxStaleMs) {
      reasons.push(`stale_price_${Math.round(ageMs / 1000)}s`);
    }
  }

  if (orderbookAnalysis?.valid && (!orderbookAnalysis.timestamp || nowMs - orderbookAnalysis.timestamp > 30000)) reasons.push("stale_orderbook");
  if (!orderbookAnalysis || !orderbookAnalysis.valid) {
    reasons.push(orderbookAnalysis?.reason || "orderbook_failed");
  }

  if (!flow || flow.emptyTrades || flow.totalTicksAnalyzed === 0) {
    reasons.push("empty_trades");
  } else if (flow.flowIncomplete) {
    reasons.push(`incomplete_flow:${(flow.incompleteWindows || []).join(",")}`);
  }

  const requiredTfs = ["1m", "3m", "5m", "15m", "30m", "60m", "1d"];
  const missingTfs = requiredTfs.filter((tf) => !candlesByTf?.[tf]?.valid || !candlesByTf[tf].meetsMin120);
  if (missingTfs.length > 0) {
    reasons.push(`missing_candles:${missingTfs.join(",")}`);
  }

  return {
    integrityPassed: reasons.length === 0,
    integrityReasons: reasons
  };
}

/**
 * 4~8. 단일 종목 정밀 데이터 수집 (체결 원본 전체 + 호가 원본 + 1/3/5/15/30/60분봉·일봉 최소 120개)
 */
export async function deepAnalyzeMarket(client, marketCode, {
  marketInfo = null,
  ticker = null,
  maxTradePages = TRADE_FLOW_CONFIG.deepScanMaxPages,
  nowMs = Date.now()
} = {}) {
  const normalizedMarket = marketCode.toUpperCase().startsWith("KRW-")
    ? marketCode.toUpperCase()
    : `KRW-${marketCode.toUpperCase()}`;

  const info = marketInfo || {
    market: normalizedMarket,
    symbol: normalizedMarket.replace("KRW-", ""),
    korean_name: normalizedMarket.replace("KRW-", "")
  };

  let activeTicker = ticker;
  const fetchFailures = [];

  if (!activeTicker) {
    try {
      const ts = await client.getTickers([normalizedMarket]);
      activeTicker = ts[0] || null;
    } catch (e) {
      fetchFailures.push({ step: "ticker", error: e.message });
    }
  }

  // 1차 호가 스냅샷
  let rawOrderbookBefore = null;
  let obBefore = { valid: false, reason: "orderbook_before_failed" };
  try {
    const obs1 = await client.getOrderbooks([normalizedMarket], { bypassCache: true });
    rawOrderbookBefore = obs1[0] || null;
    obBefore = analyzeOrderbook(rawOrderbookBefore);
  } catch (e) {
    fetchFailures.push({ step: "orderbook_before", error: e.message });
  }

  // 6. 1·3·5·15·30·60분봉 및 일봉 최소 120개 수집
  const candlesByTf = {};
  for (const unit of CANDLE_TIMEFRAMES.minutes) {
    try {
      const raw = await client.getMinuteCandles(normalizedMarket, unit, CANDLE_TIMEFRAMES.fetchCount);
      candlesByTf[`${unit}m`] = analyzeCandles(raw);
    } catch (e) {
      candlesByTf[`${unit}m`] = { valid: false, reason: e.message };
      fetchFailures.push({ step: `candle_${unit}m`, error: e.message });
    }
  }

  try {
    const rawDays = await client.getDayCandles(normalizedMarket, CANDLE_TIMEFRAMES.fetchCount);
    candlesByTf["1d"] = analyzeCandles(rawDays);
  } catch (e) {
    candlesByTf["1d"] = { valid: false, reason: e.message };
    fetchFailures.push({ step: "candle_1d", error: e.message });
  }

  // 4 & 5. 최근 1·3·5·15·30분 체결 수집 및 원본 보존
  let rawTrades = [];
  let flow = null;
  let pagesFetched = 0;
  try {
    const flowAsOf = Date.now();
    const tradeRes = await client.getTradesWithPagination(normalizedMarket, {
      maxPages: maxTradePages,
      targetWindowMs: TRADE_FLOW_CONFIG.targetWindowMs,
      nowMs: flowAsOf
    });
    rawTrades = tradeRes.trades;
    pagesFetched = tradeRes.pagesFetched;
    flow = computeTradeFlow(rawTrades, {
      nowMs: flowAsOf,
      truncatedByPageLimit: tradeRes.truncatedByPageLimit
    });
    flow.asOf = new Date(flowAsOf).toISOString();
  } catch (e) {
    fetchFailures.push({ step: "trades", error: e.message });
    flow = {
      emptyTrades: true,
      totalTicksAnalyzed: 0,
      flowIncomplete: true,
      incompleteWindows: ["1m", "3m", "5m", "15m", "30m"],
      error: e.message
    };
  }

  // 2차 호가 스냅샷 (변화량 계산)
  let rawOrderbookAfter = null;
  let obAfter = {valid:false,reason:"orderbook_after_failed"};
  let orderbookDelta = compareOrderbookDelta(null, null);
  try {
    const obs2 = await client.getOrderbooks([normalizedMarket], { bypassCache: true });
    const parsedAfter = analyzeOrderbook(obs2[0]);
    if (parsedAfter.valid) {
      rawOrderbookAfter = obs2[0];
      obAfter = parsedAfter;
      orderbookDelta = compareOrderbookDelta(obBefore, parsedAfter);
    }
  } catch (e) {
    fetchFailures.push({ step: "orderbook_after", error: e.message });
  }

  const completedMs = Date.now();
  const integrity = validateDataIntegrity({
    ticker: activeTicker,
    orderbookAnalysis: obAfter,
    flow,
    candlesByTf,
    nowMs: completedMs
  });

  const price = Number(activeTicker?.trade_price || 0);
  const acc24h = Number(activeTicker?.acc_trade_price_24h || 0);
  const changeRate = Number(activeTicker?.signed_change_rate || 0);

  return {
    market: info.market,
    symbol: info.symbol,
    koreanName: info.korean_name || info.koreanName || info.symbol,
    collectedAt: new Date(completedMs).toISOString(),
    tickerTimestamp: Number(activeTicker?.trade_timestamp || activeTicker?.timestamp || 0),
    dataAgeSec: activeTicker?.trade_timestamp ? Math.round((completedMs - Number(activeTicker.trade_timestamp)) / 1000) : null,
    price,
    accTradePrice24h: Math.round(acc24h),
    signedChangeRatePct: Number((changeRate * 100).toFixed(2)),
    integrityPassed: integrity.integrityPassed,
    integrityReasons: integrity.integrityReasons,
    tradePagesFetched: pagesFetched,
    fetchFailureCount: fetchFailures.length,
    fetchFailures,
    orderbook: obAfter,
    orderbookDelta,
    rawOrderbook: rawOrderbookAfter,
    flow,
    rawTrades,
    candles: candlesByTf
  };
}

/**
 * 3. 상위 5종목부터 정밀 분석하되, 데이터 부족(무결성 실패) 시 15종목 후보 풀에서 다음 후보를 자동 추가 분석
 */
export async function analyzeCandidatesWithFallback(candidates, deepAnalyzerFn, targetValidCount = SCREENING_RULES.deepTargetValidCount) {
  const analyzed = [];
  const validItems = [];
  const failedMarkets = [];

  for (const cand of candidates || []) {
    if (validItems.length >= targetValidCount) break;
    try {
      const detail = await deepAnalyzerFn(cand);
      analyzed.push(detail);
      if (detail.integrityPassed) {
        validItems.push(detail);
      }
    } catch (e) {
      failedMarkets.push({ market: cand.market, error: e.message });
    }
  }

  return {
    analyzed,
    validItems,
    failedMarkets,
    targetValidCount,
    reachedTargetValidCount: validItems.length >= targetValidCount
  };
}
