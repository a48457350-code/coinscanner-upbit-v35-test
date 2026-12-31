const APP_VERSION = "v3.6.1";
const LITE_DATA_URL = "./data/full_market_analysis_lite.json";
const FULL_DATA_URL = "./data/full_market_data.json";
let viewData = null;

function fmtNum(n, digits = 0) {
  if (n === null || n === undefined || Number.isNaN(n)) return "-";
  return Number(n).toLocaleString("ko-KR", { maximumFractionDigits: digits });
}

function fmtKrwCompact(n) {
  if (n === null || n === undefined) return "-";
  if (n >= 1e8) return (n / 1e8).toFixed(1) + "억";
  if (n >= 1e4) return Math.round(n / 1e4).toLocaleString("ko-KR") + "만";
  return fmtNum(n, 0);
}

function renderSummary(data) {
  const s = data.summary || {};
  const integ = data.integrity || {};
  const meta = data.meta || {};
  const cards = [
    { label: "전체 원화마켓", value: `${fmtNum(s.total_krw_markets)}종목` },
    { label: "정밀 수집 완료", value: `${fmtNum(s.collected_precision_markets)}종목` },
    { label: "정상 / 부분 / 실패", value: `${s.ok_count || 0} / ${s.partial_count || 0} / ${s.failed_count || 0}` },
    { label: "오래된 데이터 (STALE)", value: `${s.stale_count || 0}종목` },
    { label: "호가 / 30분 체결 완전성", value: `${integ.orderbook_success_rate_pct ?? "-"}% / ${integ.trades_30m_complete_rate_pct ?? "-"}%` },
    { label: "소요 시간 (Phase2 동기화)", value: `${meta.duration_sec ?? "-"}s (${meta.phase2_sync_duration_sec ?? "-"}s)` },
  ];
  document.getElementById("summaryGrid").innerHTML = cards
    .map((c) => `<div class="card"><div class="label">${c.label}</div><div class="value">${c.value}</div></div>`)
    .join("");
  document.getElementById("metaLine").textContent =
    `버전 ${meta.version || APP_VERSION} · 완료시각(UTC): ${meta.completed_at_utc || "-"} · API 호출: ${integ.api_stats?.total_calls ?? "-"}회`;
}

function renderTable() {
  if (!viewData) return;
  const q = (document.getElementById("searchInput").value || "").trim().toLowerCase();
  const stFilter = document.getElementById("statusFilter").value;
  const rkFilter = document.getElementById("riskFilter").value;

  const rows = (viewData.markets || []).filter((m) => {
    if (stFilter === "STALE") {
      if (!m.freshness?.is_stale) return false;
    } else if (stFilter !== "ALL" && m.status !== stFilter) {
      return false;
    }
    if (rkFilter === "MAJOR" && !m.risk_status?.is_major) return false;
    if (rkFilter === "WARNING" && !m.risk_status?.is_warning) return false;
    if (rkFilter === "NORMAL" && (m.risk_status?.is_major || m.risk_status?.is_warning)) return false;
    if (q) {
      const hay = `${m.market} ${m.korean_name || ""} ${m.english_name || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const tbody = document.getElementById("marketTbody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="10" style="text-align:center;color:#9ca3af;">조건에 맞는 종목이 없습니다.</td></tr>`;
    return;
  }

  tbody.innerHTML = rows.map((m) => {
    const tk = m.ticker || {};
    const ob = m.orderbook || {};
    const tr5 = m.trades?.windows?.["5m"] || {};
    const tr30 = m.trades?.windows?.["30m"] || {};
    const rsi15 = m.indicators?.["15m"]?.rsi_14;
    const chg = tk.signed_change_rate_pct;
    const chgCls = chg > 0 ? "pos" : (chg < 0 ? "neg" : "");
    const statusCls = (m.status || "failed").toLowerCase();

    let badges = `<span class="badge ${statusCls}">${m.status}</span>`;
    if (m.freshness?.is_stale) badges += `<span class="badge stale">STALE</span>`;
    if (m.risk_status?.is_major) badges += `<span class="badge major">메이저</span>`;
    if (m.risk_status?.is_warning) badges += `<span class="badge warning">투자유의</span>`;

    const cov30 = tr30.data_completeness === "COMPLETE"
      ? `<span class="badge ok">완전(100%)</span>`
      : `<span class="badge partial">불완전(${tr30.coverage_ratio_pct ?? 0}%)</span>`;

    return `<tr>
      <td><strong>${m.market}</strong><div style="font-size:0.75rem;color:#9ca3af;">${m.korean_name || ""}</div></td>
      <td>${badges}</td>
      <td>${fmtNum(tk.trade_price, 4)}</td>
      <td class="${chgCls}">${chg !== null && chg !== undefined ? (chg > 0 ? "+" : "") + chg.toFixed(2) + "%" : "-"}</td>
      <td>${fmtKrwCompact(tk.acc_trade_price_24h)}</td>
      <td>${ob.spread_pct !== null && ob.spread_pct !== undefined ? ob.spread_pct.toFixed(3) + "%" : "-"}</td>
      <td>${tr5.strength_pct !== null && tr5.strength_pct !== undefined ? tr5.strength_pct.toFixed(1) + "%" : "-"}</td>
      <td>${cov30}</td>
      <td>${rsi15 !== null && rsi15 !== undefined ? rsi15.toFixed(1) : "-"}</td>
      <td>${m.freshness?.max_component_age_sec !== null && m.freshness?.max_component_age_sec !== undefined ? m.freshness.max_component_age_sec + "s" : "-"}</td>
    </tr>`;
  }).join("");
}

async function loadData() {
  try {
    let res = await fetch(`${LITE_DATA_URL}?t=${Date.now()}`);
    if (!res.ok) {
      res = await fetch(`${FULL_DATA_URL}?t=${Date.now()}`);
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    viewData = await res.json();
    renderSummary(viewData);
    renderTable();
  } catch (err) {
    document.getElementById("metaLine").textContent = `데이터 로드 실패: ${err.message} (수동 워크플로우 실행 후 생성됩니다)`;
    document.getElementById("marketTbody").innerHTML =
      `<tr><td colspan="10" style="text-align:center;color:#f87171;">아직 수집 JSON 파일이 없습니다. GitHub Actions 수동 실행을 진행해 주세요.</td></tr>`;
  }
}

async function downloadJsonFile(url, prefix) {
  try {
    const res = await fetch(`${url}?t=${Date.now()}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const blob = await res.blob();
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    const stamp = (viewData?.meta?.completed_at_utc || new Date().toISOString()).replace(/[:.]/g, "-");
    a.href = objUrl;
    a.download = `${prefix}_${stamp}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(objUrl);
  } catch (err) {
    alert(`JSON 다운로드 실패 (${url}): ${err.message}`);
  }
}

document.getElementById("downloadLiteBtn").addEventListener("click", () => {
  downloadJsonFile(LITE_DATA_URL, "upbit_full_market_v3.6.1_lite");
});

document.getElementById("downloadFullBtn").addEventListener("click", () => {
  downloadJsonFile(FULL_DATA_URL, "upbit_full_market_v3.6.1_raw");
});

document.getElementById("copyDiagBtn").addEventListener("click", async () => {
  if (!viewData) return;
  const s = viewData.summary;
  const i = viewData.integrity;
  const m = viewData.meta;
  const text = [
    `[CoinScanner ${m.version || APP_VERSION} 수집 리포트]`,
    `전체 KRW 종목: ${s.total_krw_markets} | 정밀수집: ${s.collected_precision_markets}`,
    `정상: ${s.ok_count} / 부분: ${s.partial_count} / 실패: ${s.failed_count} / 오래됨: ${s.stale_count}`,
    `호가 성공률: ${i.orderbook_success_rate_pct}% | 30분 체결 완전성: ${i.trades_30m_complete_rate_pct}%`,
    `소요시간: ${m.duration_sec}초 (Phase2 동기화: ${m.phase2_sync_duration_sec}초)`,
    `최장 경과(캔들/체결/시세/호가): ${i.oldest_candles_age_sec}s / ${i.oldest_trades_age_sec}s / ${i.oldest_ticker_age_sec}s / ${i.oldest_orderbook_age_sec}s`,
    `완료시각(UTC): ${m.completed_at_utc}`,
  ].join("\n");
  try {
    await navigator.clipboard.writeText(text);
    const btn = document.getElementById("copyDiagBtn");
    btn.textContent = "✅ 복사 완료";
    setTimeout(() => {
      btn.textContent = "📋 수집 상태 복사";
    }, 1500);
  } catch (_err) {
    alert(text);
  }
});

document.getElementById("refreshBtn").addEventListener("click", loadData);
document.getElementById("searchInput").addEventListener("input", renderTable);
document.getElementById("statusFilter").addEventListener("change", renderTable);
document.getElementById("riskFilter").addEventListener("change", renderTable);

loadData();
