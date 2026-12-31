import { UPBIT_API_BASE, TRADE_FLOW_CONFIG, API_POLICY } from "./config.js";
import { recordUpbitSubrequest, recordRetry429, recordCache } from "./metrics.js";

const responseCache = new Map();

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function clearUpbitCacheForTest() {
  responseCache.clear();
}

export class UpbitClient {
  constructor(fetchImpl = fetch, options = {}) {
    this.fetch = fetchImpl;
    this.timeoutMs = options.timeoutMs ?? API_POLICY.timeoutMs;
    this.maxRetries = options.maxRetries ?? API_POLICY.maxRetries;
    this.baseRetryDelayMs = options.baseRetryDelayMs ?? API_POLICY.baseRetryDelayMs;
    this.minRequestIntervalMs = options.minRequestIntervalMs ?? API_POLICY.minRequestIntervalMs;
    this.lastRequestAt = 0;
  }

  async paceRequest() {
    if (this.minRequestIntervalMs <= 0) return;
    const now = Date.now();
    const wait = this.lastRequestAt + this.minRequestIntervalMs - now;
    if (wait > 0) {
      await sleep(wait);
    }
    this.lastRequestAt = Date.now();
  }

  getCached(key, ttlMs) {
    if (!ttlMs || ttlMs <= 0) return null;
    const entry = responseCache.get(key);
    if (!entry) return null;
    if (Date.now() > entry.expiresAt) {
      responseCache.delete(key);
      return null;
    }
    recordCache(true);
    return entry.data;
  }

  setCached(key, data, ttlMs) {
    if (!ttlMs || ttlMs <= 0) return;
    responseCache.set(key, { data, expiresAt: Date.now() + ttlMs });
    if (responseCache.size > 300) {
      const now = Date.now();
      for (const [k, v] of responseCache.entries()) {
        if (now > v.expiresAt) responseCache.delete(k);
      }
    }
  }

  async requestJson(path, params = {}, { cacheTtlMs = 0, bypassCache = false } = {}) {
    const url = new URL(`${UPBIT_API_BASE}${path}`);
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null && v !== "") {
        url.searchParams.set(k, String(v));
      }
    }
    const cacheKey = url.toString();

    if (!bypassCache && cacheTtlMs > 0) {
      const cached = this.getCached(cacheKey, cacheTtlMs);
      if (cached !== null) return cached;
      recordCache(false);
    }

    let lastError = null;
    for (let attempt = 0; attempt <= this.maxRetries; attempt++) {
      await this.paceRequest();
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), this.timeoutMs);

      try {
        const res = await this.fetch(cacheKey, {
          headers: { Accept: "application/json" },
          signal: controller.signal
        });
        clearTimeout(timer);

        if (res.status === 429) {
          recordUpbitSubrequest(false);
          recordRetry429();
          const retryAfter = Number(res.headers?.get?.("Retry-After"));
          const backoff = Number.isFinite(retryAfter) && retryAfter > 0
            ? retryAfter * 1000
            : this.baseRetryDelayMs * Math.pow(2, attempt);
          if (attempt < this.maxRetries) {
            await sleep(Math.min(backoff, 3000));
            continue;
          }
          throw new Error(`Upbit API ${path} rate limited (429) after ${attempt + 1} attempts`);
        }

        recordUpbitSubrequest(res.ok);
        if (!res.ok) {
          const text = await res.text().catch(() => "");
          throw new Error(`Upbit API ${path} failed (${res.status}): ${text.slice(0, 120)}`);
        }

        const data = await res.json();
        if (cacheTtlMs > 0) this.setCached(cacheKey, data, cacheTtlMs);
        return data;
      } catch (err) {
        clearTimeout(timer);
        lastError = err.name === "AbortError"
          ? new Error(`Upbit API ${path} timeout (${this.timeoutMs}ms)`)
          : err;
        if (attempt < this.maxRetries && (err.name === "AbortError" || /429|network|fetch/i.test(err.message))) {
          await sleep(this.baseRetryDelayMs * Math.pow(2, attempt));
          continue;
        }
        throw lastError;
      }
    }
    throw lastError || new Error(`Upbit API ${path} failed`);
  }

  async getMarkets(isDetails = true) {
    return this.requestJson("/market/all", { isDetails: isDetails ? "true" : "false" }, {
      cacheTtlMs: API_POLICY.cacheTtlMs.markets
    });
  }

  async getTickers(markets) {
    if (!markets || markets.length === 0) return [];
    const chunks = [];
    for (let i = 0; i < markets.length; i += 100) {
      chunks.push(markets.slice(i, i + 100));
    }
    const results = [];
    for (const chunk of chunks) {
      const data = await this.requestJson("/ticker", { markets: chunk.join(",") }, {
        cacheTtlMs: API_POLICY.cacheTtlMs.tickers
      });
      results.push(...data);
    }
    return results;
  }

  async getOrderbooks(markets, { bypassCache = false } = {}) {
    if (!markets || markets.length === 0) return [];
    const chunks = [];
    for (let i = 0; i < markets.length; i += 30) {
      chunks.push(markets.slice(i, i + 30));
    }
    const results = [];
    for (const chunk of chunks) {
      const data = await this.requestJson("/orderbook", { markets: chunk.join(",") }, {
        cacheTtlMs: bypassCache ? 0 : API_POLICY.cacheTtlMs.orderbook,
        bypassCache
      });
      results.push(...data);
    }
    return results;
  }

  async getMinuteCandles(market, unit = 5, count = 120) {
    const validUnits = [1, 3, 5, 10, 15, 30, 60, 240];
    const safeUnit = validUnits.includes(Number(unit)) ? Number(unit) : 5;
    const safeCount = Math.min(200, Math.max(1, Number(count) || 120));
    return this.requestJson(`/candles/minutes/${safeUnit}`, { market, count: safeCount }, {
      cacheTtlMs: API_POLICY.cacheTtlMs.candles
    });
  }

  async getDayCandles(market, count = 120) {
    const safeCount = Math.min(200, Math.max(1, Number(count) || 120));
    return this.requestJson("/candles/days", { market, count: safeCount }, {
      cacheTtlMs: API_POLICY.cacheTtlMs.candles
    });
  }

  /**
   * 30분(1,800초) 실제 체결 수집용 cursor 페이지네이션
   */
  async getTradesWithPagination(market, {
    maxPages = TRADE_FLOW_CONFIG.deepScanMaxPages,
    targetWindowMs = TRADE_FLOW_CONFIG.targetWindowMs,
    nowMs = Date.now()
  } = {}) {
    const allTrades = [];
    const seenIds = new Set();
    let cursor = undefined;
    let pagesFetched = 0;
    let reachedTargetWindow = false;
    const targetStartMs = nowMs - targetWindowMs;

    for (let page = 0; page < maxPages; page++) {
      const batch = await this.requestJson("/trades/ticks", {
        market,
        count: TRADE_FLOW_CONFIG.pageSize,
        cursor
      }, { cacheTtlMs: page === 0 ? API_POLICY.cacheTtlMs.trades : 0 });
      pagesFetched += 1;

      if (!Array.isArray(batch) || batch.length === 0) {
        reachedTargetWindow = true;
        break;
      }

      for (const t of batch) {
        const sid = t.sequential_id;
        if (sid !== undefined && seenIds.has(sid)) continue;
        if (sid !== undefined) seenIds.add(sid);
        allTrades.push(t);
      }

      const oldest = batch[batch.length - 1];
      if (oldest && Number(oldest.timestamp) <= targetStartMs) {
        reachedTargetWindow = true;
        break;
      }

      if (batch.length < TRADE_FLOW_CONFIG.pageSize || !oldest?.sequential_id) {
        reachedTargetWindow = batch.length < TRADE_FLOW_CONFIG.pageSize;
        break;
      }

      cursor = oldest.sequential_id;
    }

    return {
      trades: allTrades,
      pagesFetched,
      maxPages,
      reachedTargetWindow,
      truncatedByPageLimit: !reachedTargetWindow
    };
  }
}
