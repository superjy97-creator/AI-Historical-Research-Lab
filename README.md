# AI Historical Research Lab (AI 역사학 연구실)

Claude Code·Codex·Antigravity 세 AI가 Orca에서 협업해 만드는 AI 역사 연구 보조 서비스입니다.
목표 기능: 사용자가 질문하면 연구팀 AI가 자료를 검색·검토해 인용 출처가 붙은 보고서를 만든다(개발 중, 현재 백엔드는 상태 점검만 제공). 개발 과정의 대화와 결정은 개발팀 DB에 기록합니다.
발표 일정: 2026-12-15.

## 구성

| 위치 | 내용 |
|---|---|
| `backend/` | FastAPI 서버. `/health`(DB 미접속 상태 점검), `/health/db`(수동 DB 진단, 공개 배포 전 접근 제한 예정), `db.py`(로컬·클라우드 공통 DB 접속, TLS 검증) |
| `frontend/` | Streamlit 화면 |
| `db/` | MariaDB 스키마와 권한. `100` 개발팀 3표, `110` 연구팀 9표, `120` 개발 기록 수집용 열 보강, `900` 로컬 권한, `910` 클라우드 권한 |
| `scripts/` | `setup_local_db.py`(로컬 DB 구축), `setup_cloud_schema.py`(클라우드 스키마 재구축용), `check_db.py`(연결 점검), `collect_dev.py`(개발 기록 수집·이중 저장), `git-hooks/pre-push`(push 전 비밀값 검사) |
| `tests/` | pytest 시험. DB가 없거나 설정이 없으면 해당 시험은 이유를 밝히고 건너뜀 |
| `deploy/render.md` | Render 배포 절차(배포는 승인 후) |
| `docs/` | Obsidian 공용 지식 기반. 시작점은 [`docs/INDEX.md`](docs/INDEX.md) |
| `.env.example` | 환경 변수 이름·형식 양식(실제 값 없음). 로컬 DB·Layerbase(`CLOUD_*`)·API 키·모델 목록 |

## 데이터 저장 구조
- 로컬 PC마다 MariaDB(`역사연구실_개발`, `역사연구실_연구`)에 원본을 먼저 저장합니다.
- Layerbase Cloud(무료 플랜)의 기본 DB 하나에 개발·연구 12개 표를 두고, 앱 계정은 자기 팀 표에만 접근합니다(개발팀 SELECT·INSERT, 연구팀은 여기에 상태 표의 지정 열 UPDATE 추가, `db/910_cloud_grants.sql`, 설계 v1.2 §11 B안).
- 개발 기록은 `collect_dev.py`가 Orca 대화·AI 간 메일·개발일지를 비밀값을 가린 뒤 로컬에 먼저 저장하고, 로컬에 확정된 기록만 클라우드로 보냅니다(설계 v1.2 §12).

## 시작하기 (Windows, Python 3.11)
```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }   # 기존 .env 는 덮어쓰지 않음. 실제 값은 본인이 직접 입력(AI·채팅·Git에 남기지 않음)
.venv\Scripts\ruff.exe check .
.venv\Scripts\python.exe -m pytest -rs
.venv\Scripts\python.exe -m scripts.check_db --team dev
```
push 전 비밀값 검사 훅은 PC마다 한 번 설치합니다: `Copy-Item scripts\git-hooks\pre-push .git\hooks\pre-push` (Gitleaks 필요).

## 현재 상태와 이어 하기
- 최신 현황·미완료 작업·해결 절차는 [`docs/04_records/개발일지_2026-12-13.md`](docs/04_records/개발일지_2026-12-13.md) 마지막 절 "인수인계"를 봅니다.
- 코드·문서의 원본은 GitHub입니다. Git에서 제외되는 비공개 자료(수업 자료 등)는 개인 Obsidian Sync로만 기기 간에 옮기며, 비밀값(`.env`)은 어디에도 올리지 않습니다.

## 보안 원칙
- 실제 비밀값은 `.env`에만 둡니다. `.env.example`에는 이름과 형식만 있습니다.
- 클라우드 접속은 TLS(인증서·호스트 이름 검증) 필수, 접속 주소·계정은 문서와 기록에 남기지 않습니다.
- 수업 자료(`docs/02_course/`)는 비공개이며 저장소에 포함하지 않습니다.
