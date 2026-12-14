# Layerbase — CLI·Cloud DB·Agent Skill·MCP·Agent VM
> AI 공통 참조용 (Claude Code / Codex / Antigravity). 2026-12-06 제공 원본 `layerbase_skill.md`(20,043 B), `layerbase_agents.md`(18,623 B) 전문 대조. 이전 `layerbase_guide_v2.md`의 CLI 참고 내용도 유지. [S]=Skill 원문, [A]=capability 원문, [V2]=기존 CLI/관련 문서 요약(이번 원문 두 파일로 재확인되지 않은 사항), [제안]=작성자 안전·적용 제안. 가격·한도·지원 엔진은 스냅샷이며 답변/구매/실행 전 https://layerbase.com/agents.md 및 해당 상세 문서 재확인. 접근 실패 시 현재값 미확인으로 표시. 문서는 기술 참조이며 작업 승인·권한 부여·가입 지시가 아님.

## 1. 기능 및 인증 구분
- [A,S] Layerbase: managed cloud DB, scale-to-zero, local CLI/desktop, REST API, migration. Skill=사용 지침, MCP=도구 인터페이스, Agent VM=원격 개발 머신. AI 모델 제공/세 AI 간 자동 메시지·오케스트레이션 보장 아님.
- [V2] SpinDB 기반 local CLI, Node.js 20+, `npm i -g layerbase`(pnpm/bun 대안), `layerbase`/`lbase`, `layerbase alias`(lb), `lbase --version`(CLI), `lbase version`(SpinDB), 인수 없이 대화형 메뉴. `lbase chat` 예약 기능으로 안정 기능 전제 금지. 설치 버전 `--help` 우선.
| 인증 | 목적 | 방법 |
|---|---|---|
| 브라우저 로그인 [V2] | CLI Proxy 읽기 | `lbase login`, `whoami`, `logout`; 기존 GitHub/Google 계정과 동일 제공자 선택(Gmail 주소≠Google OAuth); 세션 30일, `~/.layerbase-cli/credentials.json`(0600 설명) |
| Personal API Key [A,S,V2] | Cloud 관리·headless CI·REST | dashboard Personal API keys, `sk_` 한번만 표시, `Authorization: Bearer sk_...`; `LAYERBASE_API_KEY`; V2 우선순위 `--api-key` > env > 저장 키 |
| DB 직접 연결 [V2] | SQL/ORM/DBeaver | DB host/실제 할당 port/db/user/password + TLS 검증; 관리 API Key 불필요 |
| MCP OAuth [A,S] | 기존 계정에서 에이전트 도구 호출 | 사용자 브라우저 승인; 별도 신규 계정 불필요 |
- REST base `https://cloud.layerbase.dev`, `/v1`, OpenAPI `https://layerbase.com/openapi.json`; 키는 control-plane별, multi-server 계정은 primary server 대상. `GET /v1/engines` 엔진 레지스트리. CLI headless는 브라우저 로그인 불필요. 키/토큰/DB 비밀번호는 서로 대체 불가.
- [제안] 비밀은 환경변수/Secret으로 주입, Git·프롬프트·로그·화면에 노출 금지. 기존 DB SQL 사용만 필요하면 관리 키/MCP/VM을 추가하지 않아도 됨. 관리 키 발급/사용을 LLM 토큰 과금과 혼동 금지; API 요청별 별도 과금은 원문에 명시되지 않음. 월 구독·자원·별도 AI 요금 확인.

## 2. Cloud 요금·엔진·지역 [A] — 스냅샷(현재값으로 암기 금지)
| 플랜 USD/mo | primary DB 상한 | always-on pool | 백업 | Postgres mTLS |
|---|---:|---|---|---|
| Free 0 | 2 | 없음 | 수동 1 슬롯 | X |
| Solo 5 | 2 | 768 MB RAM/1 vCPU/10 GB | 12h, 7일 | X |
| Pro 15 | 10 | 1536 MB RAM/1 vCPU/25 GB | 12h, 30일 | O |
| Custom 0 기본+서버 구독 | 공유 2, 전용은 자원 한도 | 전용 서버 always-on | 1h, 30일 | O |
- Pro 7일 trial(사람용 플랜); Pro pool block +$10/mo: +1024 MB RAM/+1 vCPU/+25 GB. pool은 모든 shared server/region 합산; create/pin/restore 초과 `409 pool_exhausted`. Free 저장 용량을 이 문서에서 별도 수치로 단정하지 않음. Free idle 15분, MySQL/MariaDB 30분; Solo unpinned 6시간. Free는 상시 운영 트래픽에 부적합. MySQL wake 약9초/MariaDB 약3초(간혹 지연), connect timeout 30초 또는 첫 접속 재시도. Performance engines(ClickHouse, QuestDB, Qdrant, Weaviate, InfluxDB), TigerBeetle always-on; TigerBeetle dedicated only. 자동 wake는 메모리 부족/동시 wake/공유 CI IP 등으로 거절될 수 있음; pipeline 전에 명시적 start 고려(그 이유로는 거절되지 않음).
- 공유 플랜 ingress/egress 종량 요금 없음, acceptable-use bandwidth 제한(https://layerbase.com/acceptable-use); dedicated는 예외, Brazil outbound allowance 있음. Dedicated 단일 tenant, shared 기본 Free allowance, 추가 shared는 별도 플랜. US 4GB/8GB/16GB: $35/65/120; Brazil $45/95/155(5/6/6 TB outbound). US만 12개월 선납 $350/650/1200(일회성 할인 구매, 월 구독 구조 유지); 상세 https://layerbase.com/pricing/dedicated. 원문 [A]는 shared 추가 Pro를, [S]는 Solo 또는 Pro를 언급하므로 실제 결합 가능 플랜 확인.
- 엔진 목록 [A]: cloud 19개. free+branchable: PostgreSQL, MariaDB, Redis, SQLite, Valkey, libSQL, DuckDB, DocumentDB, TypeDB. 유료+branchable: MySQL, Meilisearch, FerretDB, Qdrant, QuestDB, ClickHouse, InfluxDB, Weaviate. nonbranchable: CouchDB, TigerBeetle. desktop-only: MongoDB, SurrealDB, CockroachDB; cloud MongoDB 호환은 DocumentDB/FerretDB. 총 branchable 17/19. MariaDB 실제 엔진 버전/SQL 기능/권한은 레지스트리 및 서버에서 검증.
- Shared regions `us-east`(default), `eu-west`(France), 모든 플랜 추가 비용 없음. EU DB/백업은 EU, 계정/팀/운영 로그 US → 완전한 EU data residency 아님. region 생성 후 불변, 변경은 새 DB+이전. CLI ≥2.5.0 `lbase cloud create NAME --engine mariadb --region eu-west`; MCP `create_database.region`, Desktop ≥0.40.0 picker; REST POST /v1/databases에는 region 필드 없음(도달 서버에서 생성).
- Hosted apps(Filmroom/Secret Store) 신규 제공 중단; 기존 앱 유지. 일반 FastAPI 앱 호스팅으로 가정 금지. Filmroom 독립 https://filmroom.dev.

## 3. CLI: 로컬·Cloud·DB 관리 [V2, 일부 A/S]
```bash
lbase create myapp --start
lbase list
lbase info myapp
lbase logs myapp
lbase connect myapp
lbase stop myapp
lbase start myapp
lbase delete myapp
lbase cloud create my-db --engine mariadb
lbase cloud ls --json
lbase cloud start my-db
lbase cloud stop my-db
lbase cloud connect my-db
lbase cloud connection-string my-db
lbase cloud clone my-db local-copy
lbase cloud delete my-db --yes
```
- local 로그인 불필요, port 자동 또는 `--port`, stop 후 데이터 유지. Cloud `--json` 자동화, `--yes` 필요한 비대화형 명령은 도움말 확인. `--ttl 2h` 최대72h, 생존 중 primary slot 차지, 만료 자동 삭제, branch parent 불가 [A,S].
- [S] CLI ≥2.0.0 일반 출력/JSON connection string 비밀번호 `****` 마스킹. `--show-secrets`/`--reveal`로 해제 또는 `lbase cloud connection-string NAME`(항상 전체 출력). 후자 별도 안전한 변수 캡처 권장. `--json`이 비밀 보호를 보장하지 않음. 신규 SQL 사용자/비밀번호 변경은 direct 즉시, pooled는 `lbase cloud pooler sync-users NAME --json`; 비밀번호 전송 없음, `applied:false`이면 다음 pooler 시작/재시도까지 direct 이용, skipped/warnings detail 확인(제어문자 제거).
- [V2] native client PATH 필요. 접속 명령 `lbase psql NAME`, `lbase mysql NAME`, `lbase redis-cli NAME`, `lbase cloud connect NAME --print`, `lbase url NAME`; 비밀번호 전달 PG temporary PGPASSFILE(0600), MySQL/MariaDB --defaults-extra-file, Redis/Valkey REDISCLI_AUTH. 실제 출력 비밀 여부 확인.
- [V2] DB 내부 `lbase databases list NAME`, `databases create NAME DB`, `databases rename NAME OLD NEW`, `databases drop NAME DB --force`, `users create NAME USER`, `users list NAME`. 엔진별 지원 확인.
- [V2] backup/restore/clone/pull/link: `lbase backup NAME --format sql`(custom 지원 엔진 확인), `lbase restore NAME FILE`, `lbase clone NAME COPY`, `lbase pull NAME --from-env PROD_DB_URL --dry-run`(교체 전 백업 설명), `lbase link URL ALIAS`(URL 비밀 노출 주의). `lbase export docker NAME -o ./deploy` → Dockerfile/Compose/entrypoint/관련 인증 설정; 생성물 비밀 점검. 로컬 엔진은 Docker 불필요, export 실행은 필요.
- [V2] `lbase config show|detect`, `config set psql PATH`, `config unset psql`, `engines`, `deps check|install`, `doctor --dry-run`, `doctor --fix`, `logs NAME`. 포트 충돌 `--port`. `~/.spindb` 삭제는 전체 데이터 손실 위험, 첫 해결책 금지. CLI 환경변수 `LAYERBASE_CLOUD_API_URL`(관리 REST), `LAYERBASE_API_URL`(CLI Proxy) 변경은 필요한 경우만.

## 4. Branching·CI/CD [A,S]
- Cloud parent Settings에서 Branching 활성화(Copy-on-Write); standard storage는 full copy. seeded durable parent → branch → reset → delete; TTL parent 불가. branch는 primary slot 미차지, 별도 per-plan/per-DB allowance. `cloud ls`/GET /v1/databases flat list의 `parentId` 있는 행이 branch, `parentName`, `counts.primaries`/`counts.branches` 구분; raw row count 금지.
```bash
lbase cloud branch seed-db pr-123 --json
lbase cloud branch ls seed-db
lbase cloud branch delete seed-db pr-123
```
- create branch idempotent(re-run=reuse); 이름 첫 글자 letter, 이후 letters/digits/-/_; `feat/login` → `feat-login`. reset 구체 명령 도움말/branching guide 확인. [V2] local `lbase branch myapp myapp-feature`, `branch list`, `branch reset myapp-feature`, `branch delete myapp-feature`, `branch init myapp`, `branch status`, `branch prune`; Git checkout 연동 및 DATABASE_URL 고정, APFS/Btrfs/XFS reflink/ZFS 지원 여부에 따라 CoW/full copy.
- CI: Secret `LAYERBASE_API_KEY` → CLI 설치 → `lbase cloud create ci-N --engine mariadb --ttl 2h --json` → 안전하게 full URL 캡처 → seed/test → 명시 삭제(TTL safety net). branch-per-PR 우선 가능. GitHub Actions pull_request opened/synchronize/reopened/closed, PR 번호 branch명, closed 시 삭제; full URL은 `::add-mask::` 후 `GITHUB_ENV`에 저장(로그 출력 금지). 외부 fork PR Secret 제한 및 실행 코드 신뢰 검토 [제안].
- Vercel `vercel env add DATABASE_URL preview GIT_BRANCH`(다음 preview부터), teardown 시 제거. managed GitHub App/Vercel Integration은 team owner의 직접 consent만 가능, 필요한 repo 선택, dashboard integrations에서 repo/project → DB/preview mode 매핑. MCP `list_integrations`, `list_preview_mappings`, `update_preview_mapping`; mapping 생성/삭제는 dashboard. 사용자 승인 없이 권한 확대 금지.

## 5. 오류·용량·서버 선택 [A,S,V2]
| 상황 | 처리 |
|---|---|
| 429 `programmatic_create_limit_reached` | API-key primary create 월별 제한(정확한 수치 API docs), dashboard create 미계량; used/limit/resetsAt, 기존 DB/branch 재사용, reset까지 backoff; 호출당 결제와 구분 |
| 429 `rate_limited` | branch 포함 create 단기 제한, Retry-After / retryAfterSeconds 준수 |
| CLI 7 (≥2.3.0) | capacity warning: noninteractive/JSON은 생성 안 함; 이유/사용률 전달, 사용자 승인 시에만 `--accept-capacity-risk` |
| CLI 8 | 409 server_choice_required / server_not_accepting / 400 server_not_found; serverOptions/settingsUrl/reason 확인, 무한 재시도 금지 |
| CLI 5 | 일시 capacity unavailable 또는 이름 충돌, 503 server_unavailable 포함; 원인 확인 후 재시도 |
| 409 pool_exhausted | account 전체 reserved pool 초과, 배정/플랜 검토 |
- Dedicated server 선택 `--server`(cloud create/promote), REST POST /v1/databases 및 /v1/stacks `server`, MCP create_database.server: shared / server ID / dedicated(전용 1개일 때) / name. 생략 시 owner default; 여러 서버+default 없음은 사용자 선택 필요. [V2] 일반 exit 0 성공/1 일반/3 인증401/4 결제402/5 충돌409/6 quota429, 버전별 도움말 및 JSON 오류 확인. HTTP code와 process exit code 혼동 금지.

## 6. Migration·코드베이스 감사 [A,S]
- manifest/lockfile (`requirements.txt`, `pyproject.toml`, `package.json` 등)와 env 변수명/hostname/CI/Docker/Terraform 조사. generic driver만으로 provider 단정 금지. SDK: @neondatabase/*→Neon, @supabase/*→Supabase, @planetscale/database→PlanetScale, @upstash/*→Upstash, @vercel/kv→Redis, @libsql/client→Turso, algoliasearch→Algolia, meilisearch→native. env NEON_/SUPABASE_/PLANETSCALE_/UPSTASH_/ALGOLIA_/TURSO_/KV_/REDIS_/MONGODB_/CLICKHOUSE_/DATABASE_URL; 비밀값 출력 금지. hostname으로 확인. 비용 절감은 실제 기존 비용+현재 공식 가격으로 비교; 이전 강제 금지.
- 26 sources [A] (표시명, CLI ID/credential flag는 --help): Postgres 대상 Neon, Netlify DB, Supabase, Render, Fly.io, Vercel Postgres, Prisma Postgres, Xata, Other Postgres, Crunchy Bridge; Railway→postgresql/mysql/redis; Replit/Heroku→postgresql/valkey/redis; DigitalOcean→postgresql/mysql/mariadb/valkey/redis/documentdb/ferretdb; MySQL/MariaDB/PlanetScale→mysql/mariadb; Upstash/Vercel KV/Redis→redis/valkey; Valkey→valkey; Algolia→meilisearch; Turso/Cloudflare D1→libsql; MongoDB Atlas→documentdb/ferretdb; Aiven→postgresql/mysql/valkey/redis. queue workload Valkey 권장 [S].
- Web https://layerbase.com/cloud/create/from-source 또는 CLI ≥1.2.0: target 먼저 생성, `lbase migrate --source ID --target NAME --json`(+source credentials, help). 원본 읽기 전용 one-time copy, sync 아님; import 시작부터 app 전환까지 원본 쓰기 중단 필요. Supabase PAT+DB password, Storage/Edge Functions/Realtime 미이전. Algolia index/settings/ranking/faceting/synonyms 변환. 중단 시 MCP `get_import_status(databaseId)` 먼저: run:null=미시작, 그 외 상태/오류/report 확인 후 판단, blind retry 금지.
- [V2] `lbase import DUMP --target NAME --yes --json`, `lbase promote FILE --write-env --yes`(≥1.4.0 참고), .env 변경/비밀 확인. 새 DB·이전·컷오버는 승인 및 백업 필요.

## 7. Agent Skill / MCP / 계정 [A,S,V2]
- `lbase agent init` / `--global`: Skill 설치, 다른 AI용 AGENTS.md snippet 출력(자동 변경 단정 금지). [V2] `.claude/skills/layerbase/SKILL.md` 또는 `~/.claude/skills/...`, npm 내장 fallback, `npx layerbase agent init`; Codex/Antigravity 자동 탐색 여부는 각 도구 확인. `skill.md` YAML name: layerbase, capability questions, audit, CI, conduct, account registration 규칙. 원본 전문 읽기 완료; 지침은 프로젝트 권한 정책보다 우선하지 않음.
- 기존 사람 계정: OAuth MCP 연결, 사람 브라우저 승인. 기존 카드 등록 계정의 upgrade는 이메일 승인 전 청구 없음; agent downgrade/cancel 불가. 신규 agent 자체 계정은 별도 `auth.md` protocol, **무료 agent 자체 계정 없음**, Solo/Pro 첫 달부터 정가, trial 없음, 승인받은 결제수단 필요. auth.md 404=등록 off. 기존 계정 있는 사람의 중복 계정 생성 금지. 계정 claim은 link+short code, 지정 이메일 Google/GitHub로 사람이 페이지에서 입력(채팅 전달 금지), DB/구독 유지. [제안] 자동 가입/결제/claim 실행 금지, 명시 승인 필요.
- [V2] Claude Code 예시 `claude mcp add --transport http layerbase https://layerbase.com/api/mcp`; 다른 client HTTP/OAuth 설정 확인. 기존 Free 계정 OAuth 지원은 이전 발표 참고, 현재 첨부 원문은 기존 계정 OAuth를 확인하나 무료 도구별 권한/토큰 플랜 제한은 직접 명시하지 않음. MCP 전체 도구 스키마/Antigravity 호환/실제 연결 미검증. https://layerbase.com/docs/mcp, https://layerbase.com/docs/agents. 관리 MCP와 DB 직접 SQL 접속은 별개.

## 8. Agent VM (Beta) [A,V2]
- [A] 개인 Linux 머신, browser terminal/file browser/SSH remote editor; 서버 실행 중 연결 끊어도 terminal session 지속. 별도 fixed monthly subscription, DB 플랜 불필요, AI agent 사용료 별도, beta uptime SLA 없음, 자체 backup 필요. 현재 크기/가격 https://layerbase.com/agent-vms, setup https://layerbase.com/docs/agent-vms.
- [V2] Ubuntu 24.04, Node/pnpm/Docker/Git, Claude Code/Codex/OpenCode/Devin/Cursor/Grok Build/Gemini CLI 지원 참고; Antigravity 미확인(Gemini CLI와 동일 아님). GitHub App repo 최소 권한, Git worktree 병렬 작업, 공통 지침·승인 설정 활용. 서버 중지/재부팅 시 작업 중단 가능. 이전 VM 요금표는 최신 원문이 수치를 명시하지 않아 고정값으로 유지하지 않음. AI 구독 한도 확대 아님.

## 9. MariaDB·FastAPI·SelfSkill 적용 체크 [제안; 도입 확정 아님]
- 기존 수업(`07_fastapi.md`)처럼 Layerbase Direct endpoint + 실제 host/port/DB/user/password + TLS CA 검증; Windows CA 경로를 Linux에 그대로 사용 금지. Render에서 FastAPI 실행, Streamlit UI는 별도, Layerbase hosted apps 신규 중단과 구분. DB 연결에 Layerbase 관리 키 불필요. SQLAlchemy/MariaDB Connector 또는 PyMySQL은 실제 코드 기준. 휴면 30초 connect timeout, 일시 접속 재시도(쓰기 작업 무조건 재시도 금지).
- `08_self_improving_agent.md`의 MariaDB 11.8+ 요구: 실제 VERSION(), VECTOR/MHNSW/FULLTEXT/system versioning 공존, 분리 테이블 DDL, EVENT/DELETE HISTORY/SKIP LOCKED/rollback 및 계정 권한을 독립 test DB/branch에서 검증. 원본 SelfSkill TLS 설정 누락/벡터 분리 결함을 Layerbase 기능으로 자동 해결했다고 가정 금지. Event Scheduler는 managed DB 제한 가능, 승인 없이 global 설정 변경 금지. 운영 DB와 실험 DB 분리, 백업/복구 테스트, 최소 권한, 민감 로그 마스킹.
- Skill은 참조용, MCP/CLI/VM은 필요성이 입증될 때만. 생성/삭제/reset/pull/restore/promote/doctor --fix/결제/권한 변경은 명시 승인; secret은 LLM에 전달하지 않음. 원문 예시 실행 전 도움말, 대상, 비용, 영향 확인. 프로젝트의 기존 청사진·기술 스택을 강제하지 않음.

## 10. 출처·검증 상태
- [A] 사용자 직접 다운로드 `layerbase_agents.md` (377개 newline, 18,623 B), https://layerbase.com/agents.md : capability/VM/plans/dedicated/engines/regions/branching/migration/hosted apps/REST/account/CLI/CI/plan guidance/related surfaces 전문.
- [S] 사용자 직접 다운로드 `layerbase_skill.md` (380개 newline, 20,043 B), https://layerbase.com/skill.md : §1~6, §3a~f, §4a 전문. 원문 두 파일의 수치/조건이 서로 다르거나 미기재된 부분은 단정하지 않음.
- [V2] 기존 요약 `layerbase_guide_v2.md`: https://cloud.layerbase.com/docs/cli, https://layerbase.com/docs/cli, https://cloud.layerbase.com/docs/cloud/connecting/mariadb, https://cloud.layerbase.com/blog/ai-agents-can-sign-up-for-layerbase. 직접 전체 열람 제약이 있었던 자료; 이번 첨부 두 원문이 CLI/MCP/VM 상세 문서 전체를 대체하지 않음.
- 추가 원문 링크(이번 전문 열람 대상 아님): https://layerbase.com/features.md, https://layerbase.com/auth.md, https://layerbase.com/pricing.md, https://layerbase.com/docs.md, https://layerbase.com/llms.txt, https://layerbase.com/openapi.json, https://layerbase.com/docs/api, https://layerbase.com/docs/cloud/branching, https://layerbase.com/docs/cloud/backups, https://layerbase.com/docs/database-lifecycle, https://layerbase.com/docs/mcp, https://layerbase.com/docs/agent-vms. 실제 계정·CLI·MCP·VM·SQL 실행 및 결제 검증 없음. 기존 수업 파일/공식 원본/V2 변경 없음.
