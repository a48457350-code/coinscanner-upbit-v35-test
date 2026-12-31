# CoinScanner v3.6.1 FULL MARKET DATA (FIX)

업비트(UPBIT) 원화마켓(KRW) **전 종목 정밀 데이터 수집 전용** 시스템 (v3.6 독립 검증 오류 수정판, 내부 버전 `v3.6.1`).

## v3.6.1 주요 수정 내역
1. **`docs/app.js` 문법 오류 수정**: `join("\n")` 줄바꿈 이스케이프 오류 수정, `catch (_err)` 표준 바인딩 적용, GitHub Actions `node --check docs/app.js` 검사 추가.
2. **전 종목 정밀 수집 유지**: 상위 5종목 제한 및 스크리닝 제외 금지 유지.
3. **체결 수집 확장 및 WebSocket 연속 브리지**: 체결 1회 요청 `count=500`, 최대 20페이지(최대 10,000건) 페이지네이션 + Phase 1 중 WebSocket(`trade`/`orderbook`/`ticker`) 백그라운드 수집 병합 및 REST-WS 연속 구간 조기 종료.
4. **불완전 수급 엄격 차단**: 30분 체결 범위 미충족 또는 페이지네이션 중간 API 오류 시 절대 `OK` 처리하지 않고 `PARTIAL` 및 `data_completeness: "INCOMPLETE"` 명시.
5. **Phase 2 시각 동기화 및 오래된 데이터 표시**: 전체 캔들 수집 완료 후 체결·시세·호가를 연속 갱신하며, 요소별 실제 시각·경과 시간·시차를 기록하고 기준 초과 시 `is_stale: true` 및 `STALE` 배지 표시.
6. **이중 JSON 출력 (전체 원본 + 분석용 경량)**:
   - `docs/data/full_market_data.json`: 전체 원본(7시간대 120봉·전체 호가·원본 체결 포함)
   - `docs/data/full_market_analysis_lite.json`: 전 종목 분석용 경량 JSON(전 종목 핵심 호가·수급·7개 시간대 기술적 지표·최신 캔들 포함)
7. **GitHub 용량 제한 검증 및 대용량 반복 커밋 방지**: 50MB 경고 / 100MB 하드 제한 검증, `.gitignore` 차단, `actions/deploy-pages` 기반 배포로 git 이력 비대화 방지.
8. **수동 워크플로우 기본화**: 30분 자동 `schedule` 제거, `workflow_dispatch` 수동 실행 유지.

## 실행 및 검증 명령어
```bash
pip install -r requirements.txt
node --check docs/app.js
python -m unittest discover -s tests -v
python scripts/verify_live.py
```
