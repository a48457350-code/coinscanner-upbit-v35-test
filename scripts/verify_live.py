"""Run live Upbit full-market collection and print the complete v3.6.1 verification report."""

import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from collect_full_market import FullMarketCollector, write_dual_outputs


def main():
    full_out = os.path.join(SCRIPT_DIR, "..", "docs", "data", "full_market_data.json")
    lite_out = os.path.join(SCRIPT_DIR, "..", "docs", "data", "full_market_analysis_lite.json")
    cache_path = os.path.join(SCRIPT_DIR, "..", ".cache", "candles_cache.json.gz")

    collector = FullMarketCollector(cache_path=cache_path, use_ws=True)
    data = collector.collect_all()
    size_report = write_dual_outputs(data, full_out, lite_out, gzip_copy=True)

    s = data["summary"]
    integ = data["integrity"]
    api = integ["api_stats"]

    print("=== CoinScanner v3.6.1 FULL MARKET LIVE VERIFICATION REPORT ===")
    print(f"0. 내부 버전                   : {data['meta']['version']} ({data['meta']['build_tag']})")
    print(f"1. 전체 원화마켓 종목 수       : {s['total_krw_markets']}")
    print(f"2. 실제 정밀 수집 종목 수      : {s['collected_precision_markets']}")
    print(f"3. 정상 / 부분 / 실패 / 오래됨 : 정상 {s['ok_count']} / 부분 {s['partial_count']} / 실패 {s['failed_count']} / 오래됨 {s['stale_count']}")
    print(f"4. 7개 시간대 캔들 수집 성공률 : {integ['candle_success_rate_pct']}")
    print(f"   (120개 완전충족 비율)       : {integ['candle_full_120_rate_pct']}")
    print(f"5. 호가 / 30분 체결 완전성 비율: 호가 {integ['orderbook_success_rate_pct']}% / 30분 체결 완전 {integ['trades_30m_complete_rate_pct']}% (수집 자체 {integ['trades_any_rate_pct']}%)")
    print(f"6. 전체 수집 소요 시간         : {data['meta']['duration_sec']}초 (Phase2 동기화 {data['meta']['phase2_sync_duration_sec']}초)")
    print(f"7. API 호출 횟수               : 총 {api['total_calls']}회 (성공 {api['success_calls']}회)")
    print(f"8. JSON 파일 크기              : 원본 {size_report['full_json']['size_mb']} MB / 경량 {size_report['lite_json']['size_mb']} MB")
    print(f"   GitHub 100MB 제한 통과      : 원본 {size_report['full_json']['github_pages_safe']} / 경량 {size_report['lite_json']['github_pages_safe']}")
    print(f"9. 데이터 경과 시간 (최장)     : 캔들 {integ['oldest_candles_age_sec']}s / 체결 {integ['oldest_trades_age_sec']}s / 시세 {integ['oldest_ticker_age_sec']}s / 호가 {integ['oldest_orderbook_age_sec']}s")
    print(f"10. 오류 및 재시도 결과        : 재시도 {api['retry_count']}회 / 429 {api['http_429_count']}회 / 418 {api['http_418_count']}회 / 오류 {api['error_count']}건")
    print(f"    5종목 제한 제거 검증       : {s['collected_precision_markets'] > 5 and data['meta']['top5_limit_removed']}")


if __name__ == "__main__":
    main()
