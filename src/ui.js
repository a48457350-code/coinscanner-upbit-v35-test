import { APP_VERSION } from "./config.js";

export function renderMobileUi() {
  return `<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>CoinScanner UPBIT v${APP_VERSION}</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background:#0f172a; color:#f8fafc; margin:0; padding:12px; }
  .card { background:#1e293b; border-radius:10px; padding:12px; margin-bottom:12px; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .row { display:flex; gap:8px; align-items:center; margin-top:8px; }
  input { flex:1; background:#0f172a; color:#f8fafc; border:1px solid #334155; border-radius:8px; padding:10px; font-size:14px; }
  button { background:#2563eb; color:#fff; border:none; border-radius:8px; padding:11px 10px; font-size:13px; font-weight:700; cursor:pointer; width:100%; }
  button.ok { background:#059669; }
  button.sec { background:#334155; }
  button.purple { background:#7c3aed; }
  button:disabled { opacity:0.5; cursor:not-allowed; }
  .badge { display:inline-block; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:700; margin-right:6px; }
  .pass { background:#065f46; color:#a7f3d0; }
  .fail { background:#7f1d1d; color:#fecaca; }
  .meta { font-size:12px; color:#cbd5e1; line-height:1.55; }
  .item { background:#0f172a; border:1px solid #334155; border-radius:8px; padding:10px; margin-top:8px; font-size:12px; line-height:1.55; }
</style>
</head>
<body>
  <div class="card">
    <h2 style="margin:0 0 4px 0; font-size:18px;">CoinScanner UPBIT v${APP_VERSION}</h2>
    <div style="font-size:12px; color:#94a3b8; margin-bottom:10px;">실시간 데이터 수집 및 AI 분석용 원클릭 전달 (임의 타점 산출 제거)</div>

    <div class="grid">
      <button id="btnFull" onclick="runFullRealtimeAnalysis()">실시간 전체 분석</button>
      <button id="btnDeep" class="sec" onclick="runSingleDeepAnalysis()">특정 종목 정밀 분석</button>
      <button class="ok" onclick="copyForGemini()">Gemini 분석용 복사</button>
      <button class="sec" onclick="downloadJson()">JSON 다운로드</button>
    </div>
    <div class="row">
      <input id="marketInput" type="text" placeholder="정밀 분석 종목 입력 (예: AAVE 또는 KRW-AAVE)" />
    </div>
    <div class="row">
      <button class="purple" onclick="copyForChatGpt()">ChatGPT 검증용 복사</button>
    </div>
    <div id="status" style="font-size:12px; color:#38bdf8; margin-top:8px;">대기 중</div>
  </div>

  <div class="card" id="auditCard" style="display:none;">
    <div style="font-weight:700; margin-bottom:6px;">수집 상태 & 무결성 검증</div>
    <div id="auditMeta" class="meta"></div>
  </div>

  <div class="card">
    <div style="font-weight:700;">수집된 정밀 데이터 목록</div>
    <div id="resultList" style="margin-top:6px; font-size:13px; color:#94a3b8;">버튼을 눌러 실시간 데이터를 수집하세요.</div>
  </div>

  <script>
    let currentReport = null;

    function setStatus(msg) {
      document.getElementById("status").textContent = msg;
    }

    function setBusy(busy) {
      document.getElementById("btnFull").disabled = busy;
      document.getElementById("btnDeep").disabled = busy;
    }

    async function runFullRealtimeAnalysis() {
      setBusy(true);
      setStatus("1/2 전체 원화마켓 시세 수집 및 1차 후보 15종목 선별 중...");
      try {
        const screenRes = await fetch("/api/v34/screen?topN=15");
        const screenData = await screenRes.json();
        if (!screenRes.ok) throw new Error(screenData.error || "스크리닝 실패");

        const candidates = screenData.candidates || [];
        const targetValidCount = 5;
        const deepItems = [];
        const validItems = [];
        const failedMarkets = [];

        for (let i = 0; i < candidates.length; i++) {
          if (validItems.length >= targetValidCount) break;
          const c = candidates[i];
          setStatus(
            "2/2 정밀 수집 중 (유효 " + validItems.length + "/" + targetValidCount +
            ", 후보 " + (i + 1) + "/" + candidates.length + "): " + c.market
          );
          try {
            const dRes = await fetch("/api/v34/deep?market=" + encodeURIComponent(c.market));
            const dJson = await dRes.json();
            if (!dRes.ok) throw new Error(dJson.error || "조회 실패");
            deepItems.push(dJson);
            if (dJson.integrityPassed) validItems.push(dJson);
          } catch (e) {
            failedMarkets.push({ market: c.market, error: e.message });
          }
        }

        currentReport = {
          version: "${APP_VERSION}",
          role: "REALTIME_DATA_COLLECTOR_ONLY",
          collectedAt: new Date().toISOString(),
          audit: {
            ...screenData.audit,
            screenCandidatesCount: candidates.length,
            deepAttemptedCount: deepItems.length + failedMarkets.length,
            deepValidCount: validItems.length,
            deepIncompleteCount: deepItems.length - validItems.length,
            deepFailedCount: failedMarkets.length,
            deepFailedMarkets: failedMarkets
          },
          screenCandidatesTop15: candidates.map(c => ({
            market: c.market,
            koreanName: c.koreanName,
            price: c.price,
            chg24hPct: c.signedChangeRatePct,
            vol24hKrw: c.accTradePrice24h
          })),
          items: deepItems
        };

        renderReport(currentReport);
        setStatus("완료 (" + new Date().toLocaleTimeString("ko-KR") + ") - 유효 " + validItems.length + "종목 / 전체 시도 " + deepItems.length + "종목");
      } catch (e) {
        setStatus("오류: " + e.message);
      } finally {
        setBusy(false);
      }
    }

    async function runSingleDeepAnalysis() {
      const raw = document.getElementById("marketInput").value.trim().toUpperCase();
      if (!raw) return alert("종목 코드를 입력하세요. (예: AAVE 또는 KRW-AAVE)");
      const market = raw.startsWith("KRW-") ? raw : ("KRW-" + raw);

      setBusy(true);
      setStatus(market + " 정밀 데이터 수집 중 (체결 30분·호가 2회·120봉 7개 타임프레임)...");
      try {
        const res = await fetch("/api/v34/deep?market=" + encodeURIComponent(market));
        const item = await res.json();
        if (!res.ok) throw new Error(item.error || "조회 실패");

        currentReport = {
          version: "${APP_VERSION}",
          role: "REALTIME_DATA_COLLECTOR_ONLY",
          collectedAt: new Date().toISOString(),
          audit: {
            deepAttemptedCount: 1,
            deepValidCount: item.integrityPassed ? 1 : 0,
            deepIncompleteCount: item.integrityPassed ? 0 : 1,
            deepFailedCount: item.fetchFailureCount || 0,
            deepFailedMarkets: item.fetchFailures || []
          },
          items: [item]
        };

        renderReport(currentReport);
        setStatus(market + " 수집 완료 (" + new Date().toLocaleTimeString("ko-KR") + ")");
      } catch (e) {
        setStatus("오류: " + e.message);
      } finally {
        setBusy(false);
      }
    }

    function renderReport(rep) {
      const a = rep.audit || {};
      document.getElementById("auditCard").style.display = "block";
      document.getElementById("auditMeta").innerHTML =
        '수집 시각: ' + rep.collectedAt + '<br/>' +
        '전체 KRW: ' + (a.totalKrwUniverseCount ?? '-') +
        ' | 1차 후보: ' + (a.screenCandidatesCount ?? '-') +
        ' | 유효 정밀수집: ' + (a.deepValidCount ?? 0) +
        ' | 불완전: ' + (a.deepIncompleteCount ?? 0) +
        ' | API실패: ' + (a.deepFailedCount ?? 0) + '<br/>' +
        '<span style="color:#94a3b8;">※ 프로그램은 진입가·손절가·익절가를 확정하지 않으며, Gemini/ChatGPT가 독립 산출합니다.</span>';

      const el = document.getElementById("resultList");
      if (!rep.items || rep.items.length === 0) {
        el.innerHTML = "<div class='item'>수집된 종목이 없습니다.</div>";
        return;
      }

      el.innerHTML = rep.items.map(it => {
        const b = it.integrityPassed
          ? '<span class="badge pass">VALID</span>'
          : '<span class="badge fail">INCOMPLETE</span>';
        const f5 = it.flow?.windows?.["5m"] || {};
        const f15 = it.flow?.windows?.["15m"] || {};
        const f30 = it.flow?.windows?.["30m"] || {};
        const c15 = it.candles?.["15m"] || {};
        const obD = it.orderbookDelta || {};
        return '<div class="item">' +
          b + '<strong>' + it.market + ' (' + it.koreanName + ')</strong> 현재가 ' + it.price + '원 (지연 ' + (it.dataAgeSec ?? '-') + 's)<br/>' +
          '체결수급(표본 ' + (it.flow?.totalTicksAnalyzed ?? 0) + '건, ' + (it.flow?.coveredDurationSec ?? 0) + '초): ' +
          '5m 순매수 ' + (f5.netBuyValueKrw ?? 0).toLocaleString() + '원(' + (f5.strength ?? 0) + '%) | ' +
          '15m ' + (f15.strength ?? 0) + '% | 30m ' + (f30.strength ?? 0) + '%<br/>' +
          '호가 매수벽5: ' + (it.orderbook?.bidWall5Krw ?? 0).toLocaleString() + '원(변화 ' + (obD.bidWall5DeltaPct ?? 0) + '%) | ' +
          '매도벽5: ' + (it.orderbook?.askWall5Krw ?? 0).toLocaleString() + '원(변화 ' + (obD.askWall5DeltaPct ?? 0) + '%) | 스프레드 ' + (it.orderbook?.spreadPct ?? '-') + '%<br/>' +
          '15m(120봉) 지지/저항: ' + (c15.support ?? '-') + ' / ' + (c15.resistance ?? '-') + ' | ATR14: ' + (c15.atr14 ?? '-') + ' | VWAP: ' + (c15.vwap ?? '-') + ' | RSI: ' + (c15.rsi14 ?? '-') +
          (it.integrityReasons?.length ? '<br/><span style="color:#fca5a5;">무결성 사유: ' + it.integrityReasons.join(', ') + '</span>' : '') +
          '</div>';
      }).join("");
    }

    // 5. 복사용 압축 데이터 (rawTrades 전체 제외, 핵심 수급 + 가격대별 체결 집계 포함)
    function buildCompressedCopyPayload(rep) {
      return {
        version: rep.version,
        collectedAt: rep.collectedAt,
        audit: rep.audit,
        items: (rep.items || []).map(it => ({
          market: it.market,
          koreanName: it.koreanName,
          collectedAt: it.collectedAt,
          dataAgeSec: it.dataAgeSec,
          price: it.price,
          chg24hPct: it.signedChangeRatePct,
          vol24hKrw: it.accTradePrice24h,
          integrityPassed: it.integrityPassed,
          integrityReasons: it.integrityReasons,
          orderbook: it.orderbook,
          orderbookDelta: it.orderbookDelta,
          flow: it.flow,
          candles: it.candles
        }))
      };
    }

    async function copyForGemini() {
      if (!currentReport) return alert("먼저 실시간 전체 분석 또는 특정 종목 정밀 분석을 실행하세요.");
      const commandText = [
        "[Gemini 자동 분석 명령어]",
        "",
        "첨부된 실시간 업비트 데이터를 분석하고 최근 24~48시간 공식 뉴스, 호재·악재, 언락, 시장 상황을 웹 검색으로 검증해라.",
        "",
        "실제 수급과 호가창, 지지선·저항선을 종합하여 지금 매수 가능한 상위 3종목을 찾아라.",
        "",
        "각 종목의 현재가, 진입가, 손절가, 1차 익절가, 2차 익절가, 순수익률, 손익비, 가격 산출 근거를 표시해라.",
        "",
        "왕복 비용 0.6%, 순수익률 3% 이상, 실질 손절폭 3% 이하, 손익비 1.5배 이상을 적용해라.",
        "",
        "가격을 조건에 억지로 맞추지 말고 실제 매매 타점이 조건을 충족하는지 판단해라.",
        "",
        "최종 원픽 1종목을 선정하되 조건 충족 종목이 없으면 추천하지 마라.",
        "",
        "데이터가 오래됐거나 불완전하면 재수집을 요청해라.",
        "",
        "[자동 분석 명령어 끝]",
        "",
        "=== REALTIME_DATA_JSON ===",
        JSON.stringify(buildCompressedCopyPayload(currentReport))
      ].join("\\n");

      await navigator.clipboard.writeText(commandText);
      alert("Gemini 자동 분석 명령어와 핵심 수급·호가·차트 데이터가 복사되었습니다.");
    }

    async function copyForChatGpt() {
      if (!currentReport) return alert("먼저 실시간 전체 분석 또는 특정 종목 정밀 분석을 실행하세요.");
      const prompt = [
        "[ChatGPT 독립 검증 명령어]",
        "아래 실시간 업비트 수집 데이터(v${APP_VERSION})의 최신성, 체결 표본 및 1·3·5·15·30분 수급 완전성, 가격대별 체결 집계, 호가 변화량, 120봉 지표(지지/저항, ATR, VWAP, RSI, MACD)를 검증하고 독립적으로 매매 가능 여부를 판정해라.",
        "※ 호가잔량 감소를 실제 체결로 단정하지 말 것.",
        "",
        "=== VERIFY_DATA_JSON ===",
        JSON.stringify(buildCompressedCopyPayload(currentReport))
      ].join("\\n");

      await navigator.clipboard.writeText(prompt);
      alert("ChatGPT 검증용 명령어와 핵심 데이터가 복사되었습니다.");
    }

    // 5. JSON 다운로드: 체결 원본 전체(rawTrades) 및 호가 원본(rawOrderbook) 포함
    function downloadJson() {
      if (!currentReport) return alert("먼저 분석을 실행하세요.");
      const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
      const blob = new Blob([JSON.stringify(currentReport, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "coinscanner-upbit-v3.4-full-" + ts + ".json";
      a.click();
      URL.revokeObjectURL(url);
    }
  </script>
</body>
</html>`;
}
