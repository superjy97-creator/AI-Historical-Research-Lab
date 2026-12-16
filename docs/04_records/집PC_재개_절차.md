# 집 PC 재개 절차 (수료 후 환경 이전, 2026-12-15 기준)

목적: 교육장 PC에서 한 프로젝트의 기록을 보존하고, 집 PC에서 조회하며 작업을 이어 간다. 비밀값은 이 문서에 쓰지 않는다. 확인하지 못한 것은 '미확인'으로 적었다.

## 1. 무엇이 어디에 있나

| 자료 | 위치 | 집 PC에서 |
|---|---|---|
| 코드·문서(Obsidian 지식 기반 `docs/`) | 공개 저장소 `AI-Historical-Research-Lab`(하이픈) | `git clone` 으로 받는다. 수업 자료·발표 자료·`.env` 는 없다 |
| 수업 자료 `docs/02_course/` | 교육장 PC 로컬, Obsidian Sync(12/11 기록) | Sync 로 복원하거나 직접 복사. 공개하지 않는다 |
| 발표 PPT·대본·화면 `docs/06_presentation_1215/` | 교육장 PC 로컬만(Git 제외) | USB 등으로 복사. 비밀값은 담지 않는다 |
| 개발팀 대화·메시지·일지·기록 | 교육장 PC 로컬 DB(전체) + Layerbase 개발 DB(검사를 통과한 부분) | 아래 §4 |
| 연구팀 실행·승인·기록·출처·보고서·지식 | Layerbase 연구 DB(실제 실행 포함) + 교육장 PC 로컬 연구 DB(모의 시험 2건) | 아래 §4 |
| Orca 원본 대화·메일 | 교육장 PC의 Orca 저장소 | 옮겨지지 않는다. 집 PC에서는 새 세션으로 시작하고 최신 일지로 이어 간다 |
| 비밀값 `.env`, 서비스 키 | 각 PC | 옮기지 않고 집 PC에서 직접 입력한다 |
| 옛 비공개 저장소(밑줄 이름) | GitHub | 현재 작업의 기준이 아니다. 사용자가 확인한 뒤 직접 삭제한다 |

## 2. 집 PC 재개 순서

1. 공개 저장소를 받는다: `git clone https://github.com/<계정명>/AI-Historical-Research-Lab.git` (계정명은 본인 GitHub 계정). 이 절차서와 `tools/verification/preserve_dev.py`, 12/15 오후 일지는 push 한 뒤에야 저장소에 들어간다. push 여부를 먼저 확인하고, 없으면 교육장 PC의 파일을 직접 복사한다.
2. 가상환경(Python 3.11): `py -3.11 -m venv .venv` 후 PowerShell 에서 `$env:PYTHONUTF8="1"` 을 먼저 설정하고 `.venv\Scripts\python.exe -m pip install pip==26.3.1`, 이어서 `-m pip install -r requirements-dev.txt`(요구 파일은 저장소에 있다).
3. `.env` 는 `.env.example` 을 복사해 만든다(이미 있으면 덮어쓰지 않는다). 필요한 이름만 안내한다.
   - 로컬 DB: `DEV_DB_*`, `RESEARCH_DB_*` (HOST·PORT·NAME·USER·PASSWORD·TLS_MODE·SSL_CA)
   - Layerbase를 조회하거나 보낼 때만: `CLOUD_DEV_DB_*`, `CLOUD_RESEARCH_DB_*`
   - 인증용 `AUTH_TOKEN_PEPPER`(로컬과 클라우드는 서로 다른 값), 개발 기록 가명화용 `AHRL_COLLECT_ID_KEY`(32자 이상, 같은 키를 써야 가명이 일치)
   - 연구 서비스 실행용: `RESEARCH_ACCESS_CODE`, `OPENALEX_API_KEY`, `AHRL_MOCK_LLM`, `AHRL_DEV_VIEW`
   - AI 키는 실제 연구를 돌릴 때만 입력한다. 구현하지 않았거나 보류한 항목(`AUTH_IP_HASH_KEY`, 소유자 서버 키 계열)은 비워 둔다.
   - 클라우드 비밀번호는 12/14에 재설정했으므로 최신 값과 대시보드의 최신 Direct 포트를 쓴다.
4. 로컬 MariaDB 를 준비한다(없으면 설치).
   - 로컬 DB 가 없으면: `.venv\Scripts\python.exe -m scripts.setup_local_db`(사용자가 직접 실행, 로컬 포트는 고정값이므로 집 PC 포트를 확인). 최신 `db/100`·`110` 에 후속 변경이 이미 반영돼 있다.
   - 12/13에 구축한 집 PC 로컬 DB 가 남아 있으면: `setup_local_db` 를 다시 실행하지 않는다. 적용하지 않은 `db/120_dev_collect.sql`, `db/130_dev_record_time.sql` 과 개발_메시지 표 설명 보정만 관리자 계정으로 적용한다.
   - `scripts.setup_cloud_schema` 는 집 PC 에서 실행하지 않는다(Layerbase 에 이미 12개 표와 데이터가 있다. 빈 DB 를 새로 만들 때만 쓴다).
   - 이어서 `-m scripts.check_db`(`--team dev|research|cloud_dev|cloud_research`).
5. push 를 하려면 먼저 `scripts/git-hooks/pre-push` 를 `.git/hooks/` 에 복사하고 gitleaks 가 설치돼 있고 실행되는지 확인한다.
6. 시험: `.venv\Scripts\python.exe -m ruff check .`, `.venv\Scripts\python.exe -m pytest`. 집 PC DB는 시험 전용이므로 실제 자료가 든 DB에서는 전체 시험을 돌리지 않는다. `.env` 에 `CLOUD_*` 가 있으면 클라우드 DB 시험도 함께 실행된다(되돌림 방식). 클라우드 시험을 피하려면 시험 때는 `CLOUD_*` 를 비운다.
7. 작업을 이어 간다: 최신 개발일지(`docs/04_records/개발일지_2026-12-15.md`)와 `docs/00_planning/발표_이후_결정사항.md` 를 먼저 읽는다.

## 3. Layerbase 조회 방법(집 PC)

- DBeaver 로 개발 DB·연구 DB 각각에 새 연결을 만든다. 접속 주소·포트·계정은 Layerbase 대시보드의 Direct 연결 값을 쓴다(Pooled 가 아님). 계정은 팀별 앱 계정(관리자 계정은 쓰지 않음), TLS 필수, 비밀번호 저장은 끈다.
- 무료 플랜은 휴면·포트 변경이 있을 수 있어 접속이 안 되면 대시보드에서 포트를 다시 확인한다. 14일 무접속이면 보관 상태가 되므로 정기적으로 확인한다.
- 건수 확인 SQL 은 개발 DB 에서 표별 `COUNT(*)`, 연구 DB 에서 `연구_실행` 등을 센다(§5 기대값).

## 4. 로컬 복원이 가능한 범위(중요)

- **클라우드를 내려받아 로컬을 완전히 복원하는 도구는 아직 없다.** 설계상 후속 과제(C-2)였고 이번에는 만들지 않았다.
- **개발 DB 의 클라우드는 완전한 백업이 아니다.** 비식별 검사에서 보류한 메시지·기록과 사용자가 판단 대기 중인 28건은 올라가지 않았다. 메시지의 `원본_ID` 도 가명이라 로컬 원본과 직접 맞출 수 없다. 완전한 보존본은 교육장 PC의 로컬 DB 다.
- **연구 DB 의 클라우드는 실제 실행의 완전한 보존본이다**(실행 3·4번 등). 로컬 연구 DB 의 2건은 모의 시험이라 보존 가치가 낮다.
- 로컬 DB 를 통째로 가져오려면 교육장 PC 에서 사용자가 직접 내보내야 한다(DBeaver 의 데이터 내보내기 또는 MariaDB 덤프). 내보낸 파일에는 사용자 기관 관련 표식이 든 보류 28건이 포함되므로 GitHub 에 올리지 않고 개인 저장소·USB 로만 옮긴다. 이 내보내기는 이번 작업에서 실행하지 않았다.
- 새 PC 에서 이어서 수집하려면 그 PC 에서 같은 도구를 쓴다: `.venv\Scripts\python.exe -m tools.verification.preserve_dev audit` 로 점검하고 `local`, `cloud-plan`, `cloud-send <지문>` 순서로 반영한다. 원본_ID 중복 방지로 이미 있는 것은 다시 들어가지 않는다.

## 5. 2026-12-15 기준 기대값(대조용)

- Layerbase 개발 DB: 개발_대화 7 · 개발_메시지 926 · 개발_기록 95 (이후 새로 반영하면 늘어난다)
- Layerbase 연구 DB: 연구_실행 4(1·2번 모의, 3번 실패, 4번 성공)
- 교육장 PC 로컬: 개발_대화 7 · 개발_메시지 1,330 · 개발_기록 100(이후 늘어날 수 있다)

## 6. 주의

- 공개 저장소에 push 하면 Render 가 자동으로 다시 배포돼 진행 중인 연구가 끊긴다. 발표나 시연 중에는 push 하지 않는다.
- 교육장 PC 에서 입력한 비밀값(발급 토큰, 접속 코드, `AUTH_TOKEN_PEPPER` 등)은 발표 후 교체를 권한다. 교체하면 기존 토큰·복구 코드는 무효가 된다.
- 비밀값은 어떤 문서·일지·메시지에도 쓰지 않는다. 의심되면 push 전에 비밀값 검사 도구(gitleaks)로 범위를 검사한다.

## 7. 12/16 추가: Layerbase 정지와 SQL 백업으로 복원 (수료 당일 갱신)
- **상태**: 12/16 Layerbase 계정이 이용 정책(복수 무료 계정 운영 의심)으로 일시 정지돼 클라우드 DB 접속이 안 된다. 기존 데이터 보존과 백업 다운로드는 허용된다. 정상화(유료 전환 또는 고객지원 문의)는 사용자가 퇴소 후 진행한다. 신규 계정 생성·우회는 하지 않는다. 정상화 전에는 §2의 클라우드 연결(`CLOUD_*`) 시험과 클라우드 반영을 하지 않는다.
- **로컬 DB SQL 백업**: 외장하드의 `AI_Historical_Research_Lab\이전용_보관\db_backup\`에 `local_dev_*.sql`(개발 DB: 대화 7·메시지 1,420·기록 144 기준), `local_research_*.sql`(연구 DB 9표), `backup_manifest.json`(표별 행수·SHA256)이 있다. Git·Obsidian 대상이 아니므로 외장하드·직접 복사로만 옮긴다.
- **복원 순서(집 PC)**: ① MariaDB 11.x 설치 → ② 관리자 계정으로 빈 DB 두 개 생성(이름은 `.env`의 `*_NAME` 값; 문자셋 utf8mb4) → ③ 각 DB에 SQL 적용(`mariadb -u root -p <DB이름> < local_dev_....sql`, 개발·연구를 서로 다른 DB에 적용) → ④ §2의 계정 생성·권한 부여(권한 분리 유지) → ⑤ `.venv\Scripts\python.exe tools/verification/db_counts.py`로 건수를 `backup_manifest.json`과 대조.
- **클라우드 데이터(미확보, 이월)**: 12/15 오후 실제 연구 성공(실행 4)의 기록·출처·보고서와 클라우드 개발 DB(7/980/118)는 클라우드에만 있다. 12/16 사용자가 Backups 메뉴를 확인했으나 DB 상태 Stopped, 백업 없음("No backups yet"), Backup Now 비활성화라 내려받을 수 없었다. 따라서 이번 이전 사본에는 포함되지 않았다. 계정을 정상화(유료 전환 또는 고객지원 문의)한 뒤 ① DB를 다시 실행해 접속을 확인하고 ② 즉시 백업을 만들어 내려받고(`이전용_보관/layerbase_backup/`) ③ 연구 DB 실행 4건을 로컬로 옮길지 별도 결정한다. 정지 우회·신규 계정 생성은 하지 않는다. 클라우드 개발 DB 내용은 대부분 로컬 개발 DB에 있으나(보류분 제외 클라우드 ⊂ 로컬), 연구 DB 실행 3·4번은 로컬에 없다.
- **정상화 뒤 이어서 반영**: 개발 데이터는 `tools/verification/preserve_dev.py`의 `audit`→`cloud-plan`→(추가 비식별 검토)→`cloud-send`로 12/15 오후 이후분만 올린다. 보류 29건과 규칙 보류분은 계속 로컬에만 둔다.
