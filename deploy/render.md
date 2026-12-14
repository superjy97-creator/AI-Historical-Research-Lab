# Render 최소 배포

서버는 상태 점검과 시연용 연구 기능(2026-12-14)을 함께 제공한다. Render의 서비스 설정에서 저장소의
루트를 프로젝트 루트로 지정하고, 빌드 명령은 다음처럼 실행한다.

```text
pip install -r requirements-api.txt
```

시작 명령은 Render가 제공하는 포트로 Uvicorn을 실행한다.

```text
uvicorn backend.main:app --host 0.0.0.0 --port $PORT
```

## 환경 변수

Render의 Environment에 아래 이름을 직접 등록한다. 값은 저장소나 로그에 넣지 않는다.
B안(설계 v1.2 §11): 두 팀 모두 Layerbase 기본 DB(`ai_historical_research_lab`) 하나를 쓴다.
따라서 HOST·PORT·NAME 은 두 팀이 같고, USER·PASSWORD 만 팀별 앱 계정(〈개발 앱 계정〉, 〈연구 앱 계정〉)이다.
앱 계정은 관리자가 SQL 로 만든 계정이며 Layerbase 관리자 계정은 넣지 않는다.
무료 플랜은 유휴 중 포트가 바뀔 수 있으므로 접속이 끊기면 대시보드의 Direct 포트를 다시 확인한다.

```text
DEV_DB_HOST
DEV_DB_PORT
DEV_DB_NAME
DEV_DB_USER
DEV_DB_PASSWORD
DEV_DB_TLS_MODE=required
DEV_DB_SSL_CA                 # 선택: 별도 CA 파일을 서비스에 제공할 때만
RESEARCH_DB_HOST
RESEARCH_DB_PORT
RESEARCH_DB_NAME
RESEARCH_DB_USER
RESEARCH_DB_PASSWORD
RESEARCH_DB_TLS_MODE=required
RESEARCH_DB_SSL_CA            # 선택: 별도 CA 파일을 서비스에 제공할 때만
```

`backend.db`는 TLS 모드가 비어 있으면 안전한 `required`를 사용하고,
`required`에서는 인증서와 호스트 이름을 검증한다. `disabled`는 루프백에서만
허용되므로 Render나 Layerbase에서는 사용하지 않는다. `SSL_CA`를 비워 두면
Python의 certifi CA 묶음을 사용한다.

**공개 Render 서비스에는 `DEV_DB_*` 를 넣지 않는다(2026-12-15 삼자 합의).** 배포 서버에서 개발팀 DB 는 `/health/db` 의 연결 확인에만 쓰이므로
최소 권한 원칙으로 뺀다. `/health/db` 가 `dev: error`, `research: ok` 인 것이 정상이다. 팀 계정 분리·권한은 내 PC 에서 `tests/test_db_cloud.py` 로 확인한다.
`AUTH_TOKEN_PEPPER` 를 새 값으로 두면 다른 pepper 로 발급한 토큰·복구 코드는 이 서버에서 인증되지 않는다(자료는 남는다). 정한 값은 재배포에도 유지한다.

## 연구 기능 환경 변수(2026-12-14 추가, 배포 전 미검증)

```text
AUTH_TOKEN_PEPPER       # 비밀. 32자 이상 무작위. 같은 DB 의 기존 사용자를 이어 쓰려면 그 사용자를 발급한 서버의 값(2026-12-15 사용자 결정)
RESEARCH_ACCESS_CODE    # 비밀. 외부 배포 필수(없으면 토큰 발급이 거절된다)
AHRL_MOCK_LLM           # true 면 모의 응답(AI 비용 없음), false 면 이용자 키로 실제 호출
OPENALEX_API_KEY        # 비밀. OpenAlex 검색에만 사용
```

Python 버전은 저장소 루트의 `.python-version`(3.11)으로 지정한다(Render 공식 문서 python-version, 12/14 확인).

- `AHRL_DEV_VIEW`, `AHRL_DB_TARGET`, `ANTHROPIC_API_KEY` 등 서버 AI 키는 **넣지 않는다**. 개발팀 기록은 외부에 보이지 않는다.
- CrewAI 지연 import 때 Windows 실측 상주 메모리가 약 55→222MiB 늘었다. Render 512MB 적합 여부는 Linux 실측 전까지 미확인이다.
- `/health/db` 는 로그인 토큰이 있어야 한다.

## 무료 플랜 이용 정책(휴면 의무)

Layerbase 무료 DB는 최근 7일 중 25% 이상 잠들어 있어야 한다(상시 폴링·헬스체크·keep-alive 금지, 위반 시 일시 정지).
- Render 의 Health Check Path 와 외부 업타임 점검은 DB에 접속하지 않는 `/health` 만 쓴다.
- `/health/db` 는 사람이 필요할 때만 여는 수동 진단용이다. 로그인한 사용자만 열 수 있다
  (12/14부터 로그인 토큰 필요. 외부 요청 한 번에 두 팀 DB 연결을 연다). 주소를 자동 점검 도구에 등록하지 않는다.
- Streamlit 화면은 열릴 때 `/config` 만 부르고, `/health/db` 는 로그인 뒤 사이드바의 "상태 확인"을 누를 때만 부른다. 화면 주소도 업타임 점검 대상으로 등록하지 않는다.
- Render 무료 서비스의 첫 기동(콜드스타트)과 Layerbase 깨우기가 겹치면 화면의 요청 시간 제한(45초)을 넘을 수 있다.
  첫 확인이 실패하면 잠시 뒤 화면을 한 번만 다시 연다(반복 자동 재시도는 하지 않는다).

## 클라우드 스키마 적용(관리자, DBeaver)

첫 구축은 이미 검증한 아래 DBeaver 절차로 한다. 1~4단계(스키마)는 재프로비저닝·이전(C-2) 때 다음 도구로 대신할 수 있다.
`.venv\Scripts\python.exe -m scripts.setup_cloud_schema` — `.env` 의 `CLOUD_*` 에서 접속 대상·TLS만 읽고(앱 계정 불필요),
먼저 대시보드 Direct 화면의 호스트·포트를 입력받아 .env 와 대조하고(다르면 접속하지 않음), 관리자 사용자명·비밀번호는 실행할 때 숨김 입력으로 받는다.
도구를 실행하는 동안 DBeaver 등에서 다른 초기화·수동 DDL 을 하지 않는다. 빈 DB에만 100→110 을 적용하고, 정확한 12표면 생략,
부분 적용·뷰·예상 밖 객체가 있으면 쓰기 전에 중단한다. 적용 중 오류가 나면 다시 실행하지 말고 상태를 확인해 보고한다.
계정 생성·권한(5~6단계)은 이 도구가 하지 않는다. 관리자 계정으로 DBeaver 에서 아래 순서로 한다.
1. 대상 DB를 `ai_historical_research_lab` 로 명시 선택하고 `SELECT DATABASE();` 로 확인한다.
2. 기존·부분 적용 여부를 먼저 본다: `SHOW TABLES;` 에 개발_/연구_ 표가 하나라도 있으면 멈추고 보고한다.
3. `db/100_ahrl_dev.sql`, `db/110_ahrl_research.sql` 을 차례로 스크립트 실행한다. 오류가 나면 다시 실행하지 말고 `SHOW TABLES;` 로 적용된 표를 확인해 보고한다.
4. 관리자 시야에서 12표(개발 3 + 연구 9)를 확인한다.
5. 앱 계정 두 개를 비밀번호 해시 방식으로 만든다(`CREATE USER ... IDENTIFIED VIA mysql_native_password USING '해시' REQUIRE SSL`). 910 의 REVOKE 는 이 두 새 계정에만 적용된다.
6. `db/910_cloud_grants.sql` 을 실행한다.
7. 로컬에서 `python -m scripts.check_db --team cloud_dev`, `--team cloud_research` 로 계정별 3/9표를, `pytest tests/test_db_cloud.py -rs` 로 같은 DB 여부·직접 권한·PUBLIC·교차 거부를 확인한다.
   pytest는 -rs로 실행해 건너뛴 이유를 확인한다. 클라우드 설정·직접 권한·교차 거부 시험이 건너뛰어졌으면 검증을 완료 처리하지 않는다.
   앱 계정에서 PUBLIC을 확인할 수 없거나 자동 판정이 불가능하면 관리자가 프로젝트 DB·전역 유효 권한을 확인한 뒤에만 다음 단계로 진행한다.

## 사용자가 직접 할 일

1. 위 스키마·계정 절차를 마치고 TLS 접속 정보를 확인한다.
2. 위 환경 변수를 Render에 입력하고 비밀값이 로그에 나오지 않는지 확인한다. Health Check Path 는 `/health` 로 둔다.
3. 배포 후 `/health`가 `{"status":"ok"}`인지 확인한다.
4. 필요할 때만 `/health/db`를 확인한다(`dev: error`, `research: ok` 가 정상). `research` 가 `error`이면 주소·포트·권한·인증서를 확인하되 TLS 검증을 끄지 않는다.
5. `/docs`는 공개 API 문서를 끄도록 404가 되어야 한다.

## 내부 원문 자료(2026-12-15 추가)

- 배포본은 저장소의 `data/corpus`(실록 태조~철종, 삼국사기)를 그대로 읽는다. 별도 내려받기·환경 변수는 없다. 출처와 이용조건은 `data/README.md`.
- 승정원일기(`data/local`)는 크기 때문에 배포하지 않는다. 화면의 보고서에는 그 서버에 있는 자료 범위가 표시된다.
- Render 0.1 CPU 에서의 검색 시간과 메모리는 배포 후 실측한다. 왕대를 지정하지 않은 검색은 전체를 훑어 느리다.
- 수업자료의 Docker 방식 대신 위 Native Python 방식을 유지한다(PyMySQL 사용으로 시스템 라이브러리가 필요 없다).

