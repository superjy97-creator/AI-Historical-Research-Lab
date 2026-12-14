# tools

| 위치 | 내용 | Git |
|---|---|---|
| `verification/` | 다시 쓸 검증 스크립트(설정·DB 건수·API 키·스테이징 개인정보·발표 렌더). 값은 출력하지 않는다 | 관리 |
| `ai_workspace/<도구>/` | AI의 일회성 작업 파일·중간 결과 | 제외 |

- `journal_times.py`(일지 기록시각 대조), `record_fix.py`(기존 행 보정·대조·사본 시험), `ddl_denial_throwaway.py`(일회용 서버에서 DDL 거절 시험)는 `python -m tools.verification.<이름>`으로 실행한다.
- `time_audit.py`(12개 표의 시간 열·순서 점검), `dbeaver_time_check.sql`(적용 뒤 DBeaver 확인용 조회문).
- `db/130_dev_record_time.sql`은 기존 DB용 관리자 SQL(로컬·클라우드 2026-12-14 적용 완료).
- `schema_compare.py`(저장소 스키마와 실제 DB 12표 구조 대조).

발표 PPT를 다시 만들 때: `docs/06_presentation_1215`에서 `npm ci` 후 `node build_deck.js`.

## 2026-12-14 Claude Code 작업 파일 이전 판정

| 임시 폴더의 파일 | 판정 |
|---|---|
| DB 건수·설정·키 확인, 스테이징 개인정보 검사, PPT 렌더 | `verification/`으로 옮김 |
| PPT 빌드 의존성 목록 | `docs/06_presentation_1215/package.json`으로 옮김 |
| 통합 시험 스크립트(smoke) | 옮기지 않음: `tests/test_research_flow.py`와 `scripts/run_demo.py`가 대신하고, 접속 코드 도입 뒤 그대로는 동작하지 않음 |
| 브라우저 조작·캡처 자르기·일괄 수정·접속 확인 스크립트 | 옮기지 않음: 특정 화면·파일에만 맞는 일회성 |
| AI 간 요청문 초안, 로그, 렌더 그림, 작업 전 백업, 내려받은 외부 자료 | 옮기지 않음: 원본이 Orca·Git·공식 배포처에 있음 |
