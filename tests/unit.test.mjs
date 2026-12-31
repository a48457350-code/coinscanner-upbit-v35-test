import test from "node:test";
import assert from "node:assert/strict";
import * as scanner from "../src/scanner.js";
import { analyzeCandles, computeTradeFlow, analyzeOrderbook, compareOrderbookDelta } from "../src/indicators.js";
import { UpbitClient, clearUpbitCacheForTest } from "../src/upbitClient.js";
import { renderMobileUi } from "../src/ui.js";

test("1-2. scanner.js에 computeTradePlan() 임의 타점 산출 로직이 완전히 제거되었는지 검증", () => {
  assert.equal("computeTradePlan" in scanner, false, "computeTradePlan은 존재하면 안 됨");
});

test("3. 15종목 후보 풀에서 상위 5종목 분석 중 데이터 부족 시 다음 후보 자동 보충 검증", async () => {
  const candidates = Array.from({ length: 15 }, (_, i) => ({ market: `KRW-T${i + 1}` }));
  const res = await scanner.analyzeCandidatesWithFallback(
    candidates,
    async (c) => ({
      market: c.market,
      integrityPassed: c.market !== "KRW-T2" && c.market !== "KRW-T4"
    }),
    5
  );
  assert.equal(res.validItems.length, 5);
  assert.equal(res.analyzed.length, 7); // T2, T4 불완전으로 T6, T7 추가 분석
  assert.equal(res.reachedTargetValidCount, true);
});

test("4-5 & 8. 1·3·5·15·30분 수급, 가격대별 체결 집계, 빈 체결 데이터 차단 검증", () => {
  const now = 1_767_160_000_000;
  const emptyFlow = computeTradeFlow([], { nowMs: now });
  assert.equal(emptyFlow.emptyTrades, true);
  assert.equal(emptyFlow.flowIncomplete, true);

  const trades = [
    { timestamp: now - 30_000, trade_price: 1000, trade_volume: 10, ask_bid: "BID" },
    { timestamp: now - 120_000, trade_price: 1000, trade_volume: 5, ask_bid: "ASK" },
    { timestamp: now - 1_500_000, trade_price: 990, trade_volume: 20, ask_bid: "BID" }
  ];
  const flow = computeTradeFlow(trades, { nowMs: now, truncatedByPageLimit: false });
  assert.equal(flow.emptyTrades, false);
  assert.equal(flow.flowIncomplete, false);
  assert.ok(flow.windows["30m"].totalValueKrw > 0);
  assert.equal(flow.priceLevelAggregation.length, 2);
});

test("6-7. 120봉 지표(지지/저항, ATR, VWAP, RSI, MACD) 및 호가 변화 해석 주의문 검증", () => {
  const raw = [];
  for (let i = 0; i < 120; i++) {
    raw.push({
      candle_date_time_utc: `2026-12-31T05:00:00`,
      opening_price: 1000 + i,
      high_price: 1015 + i,
      low_price: 985 + i,
      trade_price: 1005 + i,
      candle_acc_trade_volume: 50 + i,
      candle_acc_trade_price: (1005 + i) * (50 + i)
    });
  }
  const c = analyzeCandles(raw);
  assert.equal(c.meetsMin120, true);
  assert.ok(c.atr14 > 0 && c.vwap > 0 && c.rsi14 !== null && c.macd !== null);

  const ob1 = analyzeOrderbook({ timestamp: 1000, orderbook_units: [{ ask_price: 1010, ask_size: 10, bid_price: 1000, bid_size: 10 }] });
  const ob2 = analyzeOrderbook({ timestamp: 2000, orderbook_units: [{ ask_price: 1010, ask_size: 5, bid_price: 1000, bid_size: 10 }] });
  const delta = compareOrderbookDelta(ob1, ob2);
  assert.ok(delta.interpretationNote.includes("실제 체결로 단정하지"));
});

test("9. API 429 재시도 및 캐싱 동작 검증", async () => {
  clearUpbitCacheForTest();
  let calls = 0;
  const mockFetch = async () => {
    calls += 1;
    if (calls === 1) return new Response("Too Many Requests", { status: 429 });
    return new Response(JSON.stringify([{ market: "KRW-BTC" }]), { status: 200 });
  };
  const client = new UpbitClient(mockFetch, { baseRetryDelayMs: 10, minRequestIntervalMs: 0 });
  const first = await client.getMarkets(true);
  const second = await client.getMarkets(true); // 캐시 히트
  assert.equal(first.length, 1);
  assert.equal(second.length, 1);
  assert.equal(calls, 2, "1회 429 재시도 후 2번째 호출은 캐시에서 반환되어야 함");
});

test("10-11. 모바일 UI 필수 5버튼 및 Gemini 자동 분석 명령어 포함 검증", () => {
  const html = renderMobileUi();
  assert.ok(html.includes("[Gemini 자동 분석 명령어]"));
  assert.ok(html.includes("[자동 분석 명령어 끝]"));
  for (const label of ["실시간 전체 분석", "특정 종목 정밀 분석", "Gemini 분석용 복사", "JSON 다운로드", "ChatGPT 검증용 복사"]) {
    assert.ok(html.includes(label));
  }
});
