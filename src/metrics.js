const isolateId = `iso-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
const isolateStartedAt = new Date().toISOString();

const counters = {
  workerRequestsTotal: 0,
  workerRequestsByRoute: {},
  upbitSubrequestsTotal: 0,
  upbitSubrequestsFailed: 0,
  upbitRetries429: 0,
  cacheHits: 0,
  cacheMisses: 0
};

export function recordWorkerRequest(routeKey) {
  counters.workerRequestsTotal += 1;
  counters.workerRequestsByRoute[routeKey] = (counters.workerRequestsByRoute[routeKey] || 0) + 1;
}

export function recordUpbitSubrequest(ok = true) {
  counters.upbitSubrequestsTotal += 1;
  if (!ok) counters.upbitSubrequestsFailed += 1;
}

export function recordRetry429() {
  counters.upbitRetries429 += 1;
}

export function recordCache(hit) {
  if (hit) counters.cacheHits += 1;
  else counters.cacheMisses += 1;
}

export function getMetricsSnapshot() {
  return {
    isolateId,
    isolateStartedAt,
    cloudflareFreePlan: {
      workerRequestsTotal: counters.workerRequestsTotal,
      workerRequestsByRoute: { ...counters.workerRequestsByRoute },
      dailyWorkerRequestLimitNote: "Cloudflare Workers Free Plan: 100,000 requests/day"
    },
    upbitApiUsage: {
      upbitSubrequestsTotal: counters.upbitSubrequestsTotal,
      upbitSubrequestsFailed: counters.upbitSubrequestsFailed,
      upbitRetries429: counters.upbitRetries429,
      cacheHits: counters.cacheHits,
      cacheMisses: counters.cacheMisses,
      subrequestPerInvocationLimitNote: "Cloudflare Workers Free Plan: max 50 subrequests per invocation"
    },
    counterLimitationNote:
      "이 카운터는 현재 Worker 인스턴스(Isolate) 메모리에만 유지되며 콜드 스타트·인스턴스 교체 시 초기화됩니다."
  };
}

export function resetMetricsForTest() {
  counters.workerRequestsTotal = 0;
  counters.workerRequestsByRoute = {};
  counters.upbitSubrequestsTotal = 0;
  counters.upbitSubrequestsFailed = 0;
  counters.upbitRetries429 = 0;
  counters.cacheHits = 0;
  counters.cacheMisses = 0;
}
