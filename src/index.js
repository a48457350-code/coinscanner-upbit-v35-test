import { APP_VERSION, DEFAULT_EXCLUDED_SYMBOLS, SCREENING_RULES } from "./config.js";
import { UpbitClient } from "./upbitClient.js";
import { recordWorkerRequest, getMetricsSnapshot } from "./metrics.js";
import { screenUniverseByTickers, deepAnalyzeMarket, analyzeCandidatesWithFallback } from "./scanner.js";
import { analyzeCandles, computeTradeFlow, analyzeOrderbook } from "./indicators.js";
import { renderMobileUi } from "./ui.js";

function jsonResponse(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization"
    }
  });
}

export default {
  async fetch(request, env = {}) {
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type, Authorization"
        }
      });
    }

    const url = new URL(request.url);
    const path = url.pathname;
    recordWorkerRequest(path);

    const client = new UpbitClient(fetch, {
      timeoutMs: Number(env.UPBIT_TIMEOUT_MS) || undefined,
      maxRetries: Number(env.UPBIT_MAX_RETRIES) || undefined
    });

    try {
      if (path === "/" || path === "/index.html") {
        return new Response(renderMobileUi(), {
          status: 200,
          headers: { "Content-Type": "text/html; charset=utf-8" }
        });
      }

      if (path === "/health" || path === "/api/metrics") {
        return jsonResponse({
          ok: true,
          version: APP_VERSION,
          timestamp: new Date().toISOString(),
          metrics: getMetricsSnapshot()
        });
      }

      // === v3.4 실시간 데이터 수집 API ===
      if (path === "/api/v34/screen" || path === "/api/v33/screen") {
        const topN = Math.min(30, Math.max(1, Number(url.searchParams.get("topN") || SCREENING_RULES.screenTopN)));
        const excludeParam = url.searchParams.get("exclude");
        const excludeSymbols = excludeParam
          ? excludeParam.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean)
          : DEFAULT_EXCLUDED_SYMBOLS;
        return jsonResponse(await screenUniverseByTickers(client, { topN, excludeSymbols }));
      }

      if (path === "/api/v34/deep" || path === "/api/v33/deep") {
        const market = url.searchParams.get("market");
        if (!market) return jsonResponse({ error: "market parameter is required" }, 400);
        return jsonResponse(await deepAnalyzeMarket(client, market));
      }

      // === v2.5 API 호환 유지 ===
      if (path === "/api/upbit/markets") {
        return jsonResponse(await client.getMarkets(true));
      }

      if (path === "/api/upbit/tickers") {
        const marketsParam = url.searchParams.get("markets");
        let markets = marketsParam ? marketsParam.split(",").filter(Boolean) : [];
        if (markets.length === 0) {
          const all = await client.getMarkets(false);
          markets = all.filter((m) => m.market.startsWith("KRW-")).map((m) => m.market);
        }
        return jsonResponse(await client.getTickers(markets));
      }

      if (path === "/api/upbit/candles") {
        const market = url.searchParams.get("market") || "KRW-BTC";
        const tf = url.searchParams.get("tf") || "5m";
        const count = Number(url.searchParams.get("count") || 120);
        if (tf === "1d" || tf === "day") {
          return jsonResponse(await client.getDayCandles(market, count));
        }
        const unit = parseInt(tf.replace("m", ""), 10) || 5;
        return jsonResponse(await client.getMinuteCandles(market, unit, count));
      }

      if (path === "/api/upbit/orderbook") {
        const market = url.searchParams.get("market") || "KRW-BTC";
        const obs = await client.getOrderbooks([market]);
        return jsonResponse({ raw: obs[0] || null, analysis: analyzeOrderbook(obs[0]) });
      }

      if (path === "/api/upbit/trades" || path === "/api/upbit/flow") {
        const market = url.searchParams.get("market") || "KRW-BTC";
        const maxPages = Math.min(8, Math.max(1, Number(url.searchParams.get("maxPages") || 5)));
        const tradeRes = await client.getTradesWithPagination(market, { maxPages });
        const flow = computeTradeFlow(tradeRes.trades, { truncatedByPageLimit: tradeRes.truncatedByPageLimit });
        return jsonResponse({ market, pagesFetched: tradeRes.pagesFetched, flow, rawTrades: tradeRes.trades });
      }

      if (path === "/api/upbit/indicators") {
        const market = url.searchParams.get("market") || "KRW-BTC";
        const [c1, c3, c5, c15, c30, c60, c1d] = await Promise.all([
          client.getMinuteCandles(market, 1, 120),
          client.getMinuteCandles(market, 3, 120),
          client.getMinuteCandles(market, 5, 120),
          client.getMinuteCandles(market, 15, 120),
          client.getMinuteCandles(market, 30, 120),
          client.getMinuteCandles(market, 60, 120),
          client.getDayCandles(market, 120)
        ]);
        return jsonResponse({
          market,
          "1m": analyzeCandles(c1),
          "3m": analyzeCandles(c3),
          "5m": analyzeCandles(c5),
          "15m": analyzeCandles(c15),
          "30m": analyzeCandles(c30),
          "60m": analyzeCandles(c60),
          "1d": analyzeCandles(c1d)
        });
      }

      if (path === "/api/scan" || path === "/api/report") {
        const screen = await screenUniverseByTickers(client, { topN: 15 });
        const fallbackRes = await analyzeCandidatesWithFallback(
          screen.candidates,
          (cand) => deepAnalyzeMarket(client, cand.market, { marketInfo: cand, ticker: cand.rawTicker, maxTradePages: 2 }),
          2 // 단일 Worker 호출 50 subrequest 한도 준수
        );
        return jsonResponse({
          version: APP_VERSION,
          collectedAt: new Date().toISOString(),
          audit: { ...screen.audit, deepValidCount: fallbackRes.validItems.length },
          items: fallbackRes.analyzed
        });
      }

      return jsonResponse({ error: "Not Found", path }, 404);
    } catch (err) {
      return jsonResponse({ error: err.message }, 500);
    }
  }
};
