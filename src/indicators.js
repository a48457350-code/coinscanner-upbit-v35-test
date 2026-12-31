import { CANDLE_TIMEFRAMES } from "./config.js";

function roundNum(v, digits = 4) {
  if (v === null || v === undefined || !Number.isFinite(v)) return null;
  return Number(v.toFixed(digits));
}

export function calcSMA(values, period) {
  if (!values || values.length < period) return null;
  const slice = values.slice(-period);
  return slice.reduce((a, b) => a + b, 0) / period;
}

export function calcEMA(values, period) {
  if (!values || values.length < period) return null;
  const k = 2 / (period + 1);
  let ema = values.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < values.length; i++) {
    ema = values[i] * k + ema * (1 - k);
  }
  return ema;
}

export function calcRSI(closes, period = 14) {
  if (!closes || closes.length <= period) return null;
  let gains = 0;
  let losses = 0;
  for (let i = 1; i <= period; i++) {
    const diff = closes[i] - closes[i - 1];
    if (diff >= 0) gains += diff;
    else losses -= diff;
  }
  let avgGain = gains / period;
  let avgLoss = losses / period;

  for (let i = period + 1; i < closes.length; i++) {
    const diff = closes[i] - closes[i - 1];
    const gain = diff > 0 ? diff : 0;
    const loss = diff < 0 ? -diff : 0;
    avgGain = (avgGain * (period - 1) + gain) / period;
    avgLoss = (avgLoss * (period - 1) + loss) / period;
  }
  if (avgLoss === 0) return 100;
  const rs = avgGain / avgLoss;
  return roundNum(100 - 100 / (1 + rs), 2);
}

export function calcMACD(closes) {
  if (!closes || closes.length < 35) return null;
  const macdSeries = [];
  for (let i = 26; i <= closes.length; i++) {
    const sub = closes.slice(0, i);
    const e12 = calcEMA(sub, 12);
    const e26 = calcEMA(sub, 26);
    if (e12 !== null && e26 !== null) macdSeries.push(e12 - e26);
  }
  if (macdSeries.length < 9) return null;
  const macdLine = macdSeries[macdSeries.length - 1];
  const signalLine = calcEMA(macdSeries, 9);
  return {
    macd: roundNum(macdLine, 4),
    signal: roundNum(signalLine, 4),
    histogram: roundNum(macdLine - signalLine, 4)
  };
}

export function calcATR(orderedCandles, period = 14) {
  if (!orderedCandles || orderedCandles.length <= period) return null;
  const trs = [];
  for (let i = 1; i < orderedCandles.length; i++) {
    const cur = orderedCandles[i];
    const prevClose = Number(orderedCandles[i - 1].trade_price);
    const high = Number(cur.high_price);
    const low = Number(cur.low_price);
    trs.push(Math.max(high - low, Math.abs(high - prevClose), Math.abs(low - prevClose)));
  }
  if (trs.length < period) return null;
  let atr = trs.slice(0, period).reduce((a, b) => a + b, 0) / period;
  for (let i = period; i < trs.length; i++) {
    atr = (atr * (period - 1) + trs[i]) / period;
  }
  const lastClose = Number(orderedCandles[orderedCandles.length - 1].trade_price);
  return {
    atr14: roundNum(atr, 4),
    atrPct: lastClose > 0 ? roundNum((atr / lastClose) * 100, 3) : null
  };
}

export function calcVWAP(orderedCandles) {
  if (!orderedCandles || orderedCandles.length === 0) return null;
  let pvSum = 0;
  let volSum = 0;
  for (const c of orderedCandles) {
    const typical = (Number(c.high_price) + Number(c.low_price) + Number(c.trade_price)) / 3;
    const vol = Number(c.candle_acc_trade_volume) || 0;
    pvSum += typical * vol;
    volSum += vol;
  }
  if (volSum <= 0) return null;
  return roundNum(pvSum / volSum, 4);
}

export function calcVolumeGrowthRate(orderedCandles) {
  if (!orderedCandles || orderedCandles.length < 10) return null;
  const recent = orderedCandles.slice(-3);
  const prev = orderedCandles.slice(-13, -3);
  if (prev.length === 0) return null;
  const avgRecent = recent.reduce((s, c) => s + (Number(c.candle_acc_trade_price) || 0), 0) / recent.length;
  const avgPrev = prev.reduce((s, c) => s + (Number(c.candle_acc_trade_price) || 0), 0) / prev.length;
  if (avgPrev <= 0) return avgRecent > 0 ? 999.99 : 0;
  return roundNum(((avgRecent - avgPrev) / avgPrev) * 100, 2);
}

/**
 * 6. 최소 120봉 기반 실제 지지선·저항선(단기 20봉 / 중기 60봉 / 전체 120봉), ATR, VWAP, RSI, MACD 계산
 */
export function analyzeCandles(rawCandles, compactLimit = CANDLE_TIMEFRAMES.compactExportCount) {
  if (!Array.isArray(rawCandles) || rawCandles.length === 0) {
    return { valid: false, reason: "empty_candles" };
  }
  const ordered = [...rawCandles].reverse();
  const closes = ordered.map((c) => Number(c.trade_price));
  const lastClose = closes[closes.length - 1];

  const win20 = ordered.slice(-20);
  const win60 = ordered.slice(-60);
  const support20 = Math.min(...win20.map((c) => Number(c.low_price)));
  const resistance20 = Math.max(...win20.map((c) => Number(c.high_price)));
  const support60 = Math.min(...win60.map((c) => Number(c.low_price)));
  const resistance60 = Math.max(...win60.map((c) => Number(c.high_price)));
  const supportAll = Math.min(...ordered.map((c) => Number(c.low_price)));
  const resistanceAll = Math.max(...ordered.map((c) => Number(c.high_price)));

  const rsi14 = calcRSI(closes, 14);
  const ma5 = calcSMA(closes, 5);
  const ma20 = calcSMA(closes, 20);
  const ma60 = calcSMA(closes, 60);
  const macd = calcMACD(closes);
  const atr = calcATR(ordered, 14);
  const vwap = calcVWAP(ordered);
  const volumeGrowthPct = calcVolumeGrowthRate(ordered);

  const rawCompact = ordered.slice(-compactLimit).map((c) => [
    c.candle_date_time_utc || c.candle_date_time_kst || "",
    Number(c.opening_price),
    Number(c.high_price),
    Number(c.low_price),
    Number(c.trade_price),
    roundNum(Number(c.candle_acc_trade_volume) || 0, 4),
    Math.round(Number(c.candle_acc_trade_price) || 0)
  ]);

  return {
    valid: true,
    count: ordered.length,
    meetsMin120: ordered.length >= 120,
    latestCandleUtc: ordered[ordered.length - 1].candle_date_time_utc || null,
    lastClose,
    support: support20,
    resistance: resistance20,
    levels: {
      support20,
      resistance20,
      support60,
      resistance60,
      supportAll,
      resistanceAll
    },
    rsi14,
    ma5: roundNum(ma5, 4),
    ma20: roundNum(ma20, 4),
    ma60: roundNum(ma60, 4),
    macd,
    atr14: atr?.atr14 ?? null,
    atrPct: atr?.atrPct ?? null,
    vwap,
    priceVsVwapPct: vwap ? roundNum(((lastClose - vwap) / vwap) * 100, 3) : null,
    volumeGrowthPct,
    rawCompactFields: ["utc", "o", "h", "l", "c", "vol", "krw"],
    rawCompact
  };
}

/**
 * 5. 가격대별 체결 집계 (복사용 핵심 수급 요약)
 */
export function aggregateTradesByPrice(trades, maxLevels = 15) {
  const map = new Map();
  for (const t of trades || []) {
    const p = Number(t.trade_price);
    const vol = Number(t.trade_volume) || 0;
    if (!(p > 0) || !(vol > 0)) continue;
    const val = p * vol;
    let rec = map.get(p);
    if (!rec) {
      rec = { price: p, buyKrw: 0, sellKrw: 0, totalKrw: 0, netKrw: 0, count: 0 };
      map.set(p, rec);
    }
    if (t.ask_bid === "BID") rec.buyKrw += val;
    else rec.sellKrw += val;
    rec.totalKrw += val;
    rec.netKrw = rec.buyKrw - rec.sellKrw;
    rec.count += 1;
  }

  return [...map.values()]
    .sort((a, b) => b.totalKrw - a.totalKrw)
    .slice(0, maxLevels)
    .map((r) => ({
      price: r.price,
      buyKrw: Math.round(r.buyKrw),
      sellKrw: Math.round(r.sellKrw),
      netKrw: Math.round(r.netKrw),
      totalKrw: Math.round(r.totalKrw),
      count: r.count
    }));
}

/**
 * 4 & 8. 최근 1·3·5·15·30분 실제 체결 수급 계산 및 빈 체결/수집범위 검증
 */
export function computeTradeFlow(trades, {
  nowMs = Date.now(),
  truncatedByPageLimit = false
} = {}) {
  const safeTrades = Array.isArray(trades) ? trades : [];
  const timestamps = safeTrades.map((t) => Number(t.timestamp)).filter((n) => Number.isFinite(n));
  const oldestTs = timestamps.length > 0 ? Math.min(...timestamps) : null;
  const newestTs = timestamps.length > 0 ? Math.max(...timestamps) : null;

  const evaluateWindow = (windowSec) => {
    const windowMs = windowSec * 1000;
    const startMs = nowMs - windowMs;
    const inWindow = safeTrades.filter((t) => Number(t.timestamp) >= startMs && Number(t.timestamp) <= nowMs + 5000);

    let buyValueKrw = 0;
    let sellValueKrw = 0;
    let buyVolume = 0;
    let sellVolume = 0;
    let largeTradeCount = 0;

    for (const t of inWindow) {
      const price = Number(t.trade_price) || 0;
      const vol = Number(t.trade_volume) || 0;
      const val = price * vol;
      if (val >= 10_000_000) largeTradeCount += 1;
      if (t.ask_bid === "BID") {
        buyValueKrw += val;
        buyVolume += vol;
      } else {
        sellValueKrw += val;
        sellVolume += vol;
      }
    }

    const totalValueKrw = buyValueKrw + sellValueKrw;
    const netBuyValueKrw = buyValueKrw - sellValueKrw;
    const strength = sellValueKrw > 0
      ? roundNum((buyValueKrw / sellValueKrw) * 100, 2)
      : (buyValueKrw > 0 ? 999.99 : 0);

    const coveredFullWindow = !(truncatedByPageLimit && (oldestTs === null || oldestTs > startMs));
    const hasSample = inWindow.length > 0;
    const complete = coveredFullWindow && safeTrades.length > 0;

    return {
      windowSec,
      complete,
      hasSample,
      tradeCount: inWindow.length,
      largeTradeCount10mKrw: largeTradeCount,
      buyValueKrw: Math.round(buyValueKrw),
      sellValueKrw: Math.round(sellValueKrw),
      totalValueKrw: Math.round(totalValueKrw),
      netBuyValueKrw: Math.round(netBuyValueKrw),
      buyVolume: roundNum(buyVolume, 6),
      sellVolume: roundNum(sellVolume, 6),
      strength
    };
  };

  const w1m = evaluateWindow(60);
  const w3m = evaluateWindow(180);
  const w5m = evaluateWindow(300);
  const w15m = evaluateWindow(900);
  const w30m = evaluateWindow(1800);

  // 거래대금 증가율: 최근 5분 분당 평균 vs 직전 10분(5~15분) 분당 평균
  const prev10mKrw = Math.max(0, w15m.totalValueKrw - w5m.totalValueKrw);
  const avgPerMinRecent5m = w5m.totalValueKrw / 5;
  const avgPerMinPrev10m = prev10mKrw / 10;
  const tradeValueGrowth5mVsPrev10mPct = avgPerMinPrev10m > 0
    ? roundNum(((avgPerMinRecent5m - avgPerMinPrev10m) / avgPerMinPrev10m) * 100, 2)
    : (avgPerMinRecent5m > 0 ? 999.99 : 0);

  const incompleteWindows = [];
  if (!w1m.complete) incompleteWindows.push("1m");
  if (!w3m.complete) incompleteWindows.push("3m");
  if (!w5m.complete) incompleteWindows.push("5m");
  if (!w15m.complete) incompleteWindows.push("15m");
  if (!w30m.complete) incompleteWindows.push("30m");

  const emptyTrades = safeTrades.length === 0;

  return {
    emptyTrades,
    totalTicksAnalyzed: safeTrades.length,
    oldestTs,
    newestTs,
    coveredDurationSec: oldestTs && newestTs ? Math.round((newestTs - oldestTs) / 1000) : 0,
    truncatedByPageLimit,
    flowIncomplete: emptyTrades || incompleteWindows.length > 0,
    incompleteWindows,
    tradeValueGrowth5mVsPrev10mPct,
    windows: { "1m": w1m, "3m": w3m, "5m": w5m, "15m": w15m, "30m": w30m },
    priceLevelAggregation: aggregateTradesByPrice(safeTrades, 15)
  };
}

/**
 * 7. 호가창 원본, 매수벽·매도벽 가격 및 잔량, 스프레드 제공
 */
export function analyzeOrderbook(ob) {
  if (!ob || !Array.isArray(ob.orderbook_units) || ob.orderbook_units.length === 0) {
    return { valid: false, reason: "orderbook_empty_or_failed" };
  }
  const units = ob.orderbook_units;
  const top5 = units.slice(0, 5);
  const top10 = units.slice(0, 10);

  const bestAsk = Number(units[0].ask_price);
  const bestBid = Number(units[0].bid_price);
  if (!(bestAsk > 0 && bestBid > 0 && bestAsk >= bestBid)) {
    return { valid: false, reason: "orderbook_invalid_prices" };
  }

  const bidWall5 = top5.reduce((s, u) => s + Number(u.bid_price) * Number(u.bid_size), 0);
  const askWall5 = top5.reduce((s, u) => s + Number(u.ask_price) * Number(u.ask_size), 0);
  const bidWall10 = top10.reduce((s, u) => s + Number(u.bid_price) * Number(u.bid_size), 0);
  const askWall10 = top10.reduce((s, u) => s + Number(u.ask_price) * Number(u.ask_size), 0);
  const spreadPct = roundNum(((bestAsk - bestBid) / bestBid) * 100, 4);

  // 최대 매수벽/매도벽 가격 및 잔량 식별
  let maxBidWall = { price: 0, size: 0, krw: 0 };
  let maxAskWall = { price: 0, size: 0, krw: 0 };
  for (const u of top10) {
    const bKrw = Number(u.bid_price) * Number(u.bid_size);
    const aKrw = Number(u.ask_price) * Number(u.ask_size);
    if (bKrw > maxBidWall.krw) {
      maxBidWall = { price: Number(u.bid_price), size: roundNum(Number(u.bid_size), 4), krw: Math.round(bKrw) };
    }
    if (aKrw > maxAskWall.krw) {
      maxAskWall = { price: Number(u.ask_price), size: roundNum(Number(u.ask_size), 4), krw: Math.round(aKrw) };
    }
  }

  const top10Compact = top10.map((u) => [
    Number(u.ask_price),
    roundNum(Number(u.ask_size), 4),
    Number(u.bid_price),
    roundNum(Number(u.bid_size), 4)
  ]);

  return {
    valid: true,
    timestamp: Number(ob.timestamp) || null,
    bestBid,
    bestAsk,
    spreadPct,
    bidWall5Krw: Math.round(bidWall5),
    askWall5Krw: Math.round(askWall5),
    bidWall10Krw: Math.round(bidWall10),
    askWall10Krw: Math.round(askWall10),
    bidAskRatio5: askWall5 > 0 ? roundNum(bidWall5 / askWall5, 2) : 0,
    bidAskRatio10: askWall10 > 0 ? roundNum(bidWall10 / askWall10, 2) : 0,
    maxBidWall,
    maxAskWall,
    top10Fields: ["askP", "askS", "bidP", "bidS"],
    top10Compact
  };
}

/**
 * 7. 2회 호가 스냅샷 변화량 계산 (호가잔량 감소를 실제 체결로 단정 금지 명시)
 */
export function compareOrderbookDelta(beforeOb, afterOb) {
  if (!beforeOb?.valid || !afterOb?.valid) {
    return {
      valid: false,
      reason: "insufficient_orderbook_snapshots",
      interpretationNote: "호가잔량 감소는 주문 취소(허매수/허매도 철회)일 수 있으며 실제 체결로 단정할 수 없습니다."
    };
  }
  const bidWall5DeltaKrw = afterOb.bidWall5Krw - beforeOb.bidWall5Krw;
  const askWall5DeltaKrw = afterOb.askWall5Krw - beforeOb.askWall5Krw;
  const bidWall10DeltaKrw = afterOb.bidWall10Krw - beforeOb.bidWall10Krw;
  const askWall10DeltaKrw = afterOb.askWall10Krw - beforeOb.askWall10Krw;
  const pct = (delta, base) => (base > 0 ? roundNum((delta / base) * 100, 2) : 0);

  return {
    valid: true,
    elapsedMs: (afterOb.timestamp && beforeOb.timestamp) ? (afterOb.timestamp - beforeOb.timestamp) : null,
    bidWall5DeltaKrw,
    askWall5DeltaKrw,
    bidWall5DeltaPct: pct(bidWall5DeltaKrw, beforeOb.bidWall5Krw),
    askWall5DeltaPct: pct(askWall5DeltaKrw, beforeOb.askWall5Krw),
    bidWall10DeltaKrw,
    askWall10DeltaKrw,
    bidWall10DeltaPct: pct(bidWall10DeltaKrw, beforeOb.bidWall10Krw),
    askWall10DeltaPct: pct(askWall10DeltaKrw, beforeOb.askWall10Krw),
    interpretationNote:
      "호가잔량 변화는 주문 추가/취소와 체결이 혼재된 결과입니다. 호가잔량 감소를 실제 체결로 단정하지 말고 반드시 체결 수급(flow)과 교차 확인하세요."
  };
}
