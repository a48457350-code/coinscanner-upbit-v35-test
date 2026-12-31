import test from "node:test";
import assert from "node:assert/strict";
import { UpbitClient } from "../src/upbitClient.js";
import { deepAnalyzeMarket } from "../src/scanner.js";

const client = new UpbitClient();

test("v3.4 실시간 API 테스트 (120봉 7개 타임프레임·1/3/5/15/30분 수급·호가 원본/변화)", async () => {
  const detail = await deepAnalyzeMarket(client, "KRW-BTC", { maxTradePages: 2 });
  assert.ok(detail.price > 0);
  assert.equal(detail.orderbook.valid, true);
  assert.equal(detail.orderbookDelta.valid, true);
  assert.ok(Array.isArray(detail.rawTrades) && detail.rawTrades.length > 0);
  for (const tf of ["1m", "3m", "5m", "15m", "30m", "60m", "1d"]) {
    assert.equal(detail.candles[tf].valid, true, `${tf} 유효해야 함`);
    assert.equal(detail.candles[tf].meetsMin120, true, `${tf} 최소 120봉 충족해야 함`);
  }
});
