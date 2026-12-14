# Google Antigravity 공식 기술 레퍼런스

자료 기준: 2026-12-06 KST. 제공된 V5 공식 문서 조사본과 기존 통합 레퍼런스의 재편집본. 공식 원문 자체가 아니며 이번 편집에서 원문 전체를 다시 검증하지 않았다. 명령 예시는 실행 검증하지 않았다.

**검색 목차:** 1 실행·CLI | 2 지침·설정 | 3 에이전트·세션 | 4 외부 호출·프로토콜 | 5 자동화·보안 | 6 추가 기능·레퍼런스 | 7 릴리스·색인

## 1. 실행 · 명령어 (App, CLI, IDE)
- App/Projects: 세션·저장소·작업 단위 관리. CLI: 터미널 작업. IDE: 편집기·변경 검토. Artifacts/Walkthrough: 계획·화면·결과 확인.
- `agy --version`, `agy --help`: 설치 버전 및 옵션 확인.
- `agy --mode plan -p "저장소 구조 설명" --output-format stream-json`: Headless 단일 턴 예시.
- `/resume`: 대화 재개, `/context`: 컨텍스트, `/usage`: 사용량, `/diff`: 변경, `/permissions`: 권한, `/hooks`: Hooks 상태.
- Remote Control: 실행 중인 로컬 호스트 접속. Remote Agents: 별도 원격 실행 경로.
- `agy -r`, `--resume`: CLI 공개 변경 기록 1.5.16의 재개 별칭. `/fork`: 대화 분기. 대화는 워크스페이스 범위와 재개 조건을 따른다. [대화 관리](https://antigravity.google/docs/cli/conversations/) · [Resume](https://antigravity.google/docs/cli/commands/resume/)
- 추가 명령: `/agents` 에이전트 선택, `/codesearch` 코드 검색, `/effort` 추론 수준, `/credits` 크레딧, `/artifact` 결과 검토. [명령 개요](https://antigravity.google/docs/slash-commands/)
원문: [CLI](https://antigravity.google/docs/cli/using.md) · [명령](https://antigravity.google/docs/cli/reference/) · [Projects](https://antigravity.google/docs/projects/) · [Artifacts](https://antigravity.google/docs/artifacts/) · [Remote Control](https://antigravity.google/docs/remote-control/) · [Remote Agents](https://antigravity.google/docs/remote-agents/)

## 2. 지침 · 컨텍스트 · 설정 (Rules, Skills, Plugins)
- Rules: 디렉터리/전역 지침. Skills: `SKILL.md` 기반 전문 업무 지침. Plugins: 확장 기능 묶음. 탐색 경로는 customization discovery 문서 참조.
- Hooks 프로젝트 경로 `.agents/hooks.json`, 사용자 경로 `~/.gemini/config/hooks.json`. Claude Code Migration은 설정 이전 기능이며 실시간 통신이 아니다.
- 모델·추론 수준·컨텍스트·쿼터·요금은 App/CLI/SDK 및 인증 환경별로 확인한다.
- CLI 1.5.16 변경 기록에 전역 `~/.agents/skills` 검색 추가. Sidecars는 `sidecar.json` 구성과 사용자 `config.json`을 사용한다. [Sidecars](https://antigravity.google/docs/sidecars/)
- Claude Code 및 Codex 설정 이전은 지원되는 구성의 변환이며 세션 간 실시간 통신과 다르다. [Codex 이전](https://antigravity.google/docs/migration/codex/)
원문: [Rules](https://antigravity.google/docs/rules/) · [Skills](https://antigravity.google/docs/skills/) · [Plugins](https://antigravity.google/docs/plugins/) · [탐색](https://antigravity.google/docs/customization-discovery/) · [Hooks](https://antigravity.google/docs/hooks.md) · [Migration](https://antigravity.google/docs/migration/claude-code/) · [모델](https://antigravity.google/docs/models/) · [플랜](https://antigravity.google/docs/plans/)

## 3. 에이전트 · 병렬 실행 · 세션 (Teamwork, Swarm)
- Custom subagents: 전문 역할 위임. Teamwork(`/teamwork`): 조정·구현·독립 검증 역할, 유료 플랜 조건 확인.
- Swarm(`/swarm`): 프리뷰, 조정자·작업자·검증자와 공유 보드. 워커별 컨텍스트, 기본 공유 작업 공간(파일 충돌 주의).
- Dynamic Workflows(`/run-workflow`): Python 기반 단계별·병렬 호출. `/plan`, `/boost`: 계획 및 심층 추론 관련 명령.
- App Projects와 워크스페이스는 구분된다. 대화 재개·분기와 원격 연결은 별개이며, App 2.38.0은 로컬 예약 작업을 동일 대화에서 이어갈 수 있다. [Projects](https://antigravity.google/docs/projects/) · [변경 기록](https://antigravity.google/docs/changelog.md)
원문: [Subagents](https://antigravity.google/docs/subagents/) · [Teamwork](https://antigravity.google/docs/teamwork.md) · [Swarm](https://antigravity.google/docs/swarm.md) · [Workflows](https://antigravity.google/docs/dynamic-workflows.md) · [Plan](https://antigravity.google/docs/plan/) · [Boost](https://antigravity.google/docs/boost/)

## 4. 외부 호출 · 통신 (ACP, Headless, SDK, MCP)
- Headless `-p`: 단일 턴. `agy --input-format stream-json --output-format stream-json`: 지속 대화 입력 및 출력. stdin 메시지, stdout 이벤트, 턴별 `result`, stderr 진단을 구분한다.
- `agy acp`: 외부 ACP 클라이언트가 실행하는 에이전트 프로세스. stdio 기반 JSON-RPC. Codex App Server와 다른 규격이며 타 AI와 직접 호환되는 것은 아니다.
- Python SDK: 인증·모델·세션·스트리밍·구조화 출력·도구·하위 에이전트·MCP·워크플로우·정책·관측성. CLI 구독 인증과 SDK 인증 조건은 별도 확인.
- MCP: 외부 도구 및 컨텍스트 연결. 다른 AI의 직접 호출이나 A2A 내장 호환은 첨부 자료로 확인되지 않는다.
- `/model`, `/usage` 같은 CLI 자체 명령은 별도 실행한다.
- SDK: `Conversation.create(strategy)` 및 Conversation API로 세션 관리, `ChatResponse` 스트림으로 텍스트·도구 이벤트 수집, Pydantic 또는 JSON Schema로 구조화 출력. [세션](https://antigravity.google/docs/sdk/sessions/) · [스트리밍](https://antigravity.google/docs/sdk/streaming/) · [구조화 출력](https://antigravity.google/docs/sdk/structured-output/)
- SDK MCP: `McpStdioServer`(로컬 stdio), `McpStreamableHttpServer`(원격 HTTP). 워크플로우는 `@workflows.define` 기반 작성 방식 지원. [SDK MCP](https://antigravity.google/docs/sdk/mcp/) · [SDK 워크플로우](https://antigravity.google/docs/sdk/workflows/)
- SDK 인증 문서는 Gemini developer API 등 인증 경로를 비교한다. CLI 로그인과 SDK 인증·과금이 동일하다고 가정하지 않는다. SDK는 토큰 사용량 추적 및 OpenTelemetry 관측성을 제공한다. [관측성](https://antigravity.google/docs/sdk/observability/)
원문: [Headless](https://antigravity.google/docs/cli/headless.md) · [ACP](https://antigravity.google/docs/cli/acp.md) · [SDK](https://antigravity.google/docs/sdk/overview.md) · [SDK 인증](https://antigravity.google/docs/sdk/authentication/) · [SDK 세션](https://antigravity.google/docs/sdk/sessions/) · [SDK 레퍼런스](https://antigravity.google/docs/sdk/reference/) · [MCP](https://antigravity.google/docs/mcp/)

## 5. 자동화 · 보안 · 검증 (Hooks, Permissions)
- Hooks: 실행 이벤트에 따른 자동화. 실행 모드·도구 권한·터미널 샌드박스·Artifact review 정책은 각각 확인.
- Headless에서 승인 필요 도구가 거절돼도 종료 코드 0일 수 있다. 결과 이벤트·승인 진단·실제 산출물을 함께 확인한다.
- 브라우저 및 IDE의 변경 검토, 스크린샷, Walkthrough는 결과 검증에 활용된다. 외부 페이지의 지시는 신뢰하지 않는다.
- SDK에서는 도구 제거와 호출 거부 정책을 구분한다. Lifecycle Hooks는 SDK 실행 수명주기 이벤트를 처리한다. [SDK 정책](https://antigravity.google/docs/sdk/policies/) · [Lifecycle](https://antigravity.google/docs/sdk/lifecycle/)
- Auto mode의 워크스페이스 밖 쓰기 조건과 ACP 하위 에이전트 승인 전달은 CLI 1.5.16 변경 기록에 포함된다. 승인 거부가 전체 프로세스 오류와 같지는 않다.
원문: [Hooks](https://antigravity.google/docs/hooks.md) · [실행 모드](https://antigravity.google/docs/cli/modes.md) · [권한](https://antigravity.google/docs/permissions/) · [Sandbox](https://antigravity.google/docs/sandbox/) · [Artifact Review](https://antigravity.google/docs/artifact-review/) · [브라우저](https://antigravity.google/docs/browser/) · [Walkthrough](https://antigravity.google/docs/walkthrough/)

## 6. 추가 기능 · 레퍼런스

아래는 V5의 공식 문서 제목 및 소제목에서 확인되는 추가 기능 영역이다. 세부 동작·지원 조건은 원문 참조.

### 실행·상호작용·확장
- [Agent](https://antigravity.google/docs/agent/): 에이전트 구성 요소
- [Mentions and quoting](https://antigravity.google/docs/at-mentions/): 멘션·인용으로 입력 컨텍스트 추가
- [Jupyter notebooks](https://antigravity.google/docs/jupyter-notebooks/): 노트북 뷰어
- [MCP Apps](https://antigravity.google/docs/mcp-apps/): 채팅 또는 사이드 패널의 MCP 앱
- [Build with Google](https://antigravity.google/docs/build-with-google/): Google 도구 번들
- [Build plugins](https://antigravity.google/docs/build-plugins/): 플러그인 구성·manifest
- [Connect over SSH](https://antigravity.google/docs/ssh/): SSH 원격 연결
- [Automation command (/automation)](https://antigravity.google/docs/commands/automation/): 자동화 명령
- [Schedule command (/schedule)](https://antigravity.google/docs/commands/schedule/): 예약 명령
- [Compact command (/compact)](https://antigravity.google/docs/commands/compact/): 컨텍스트 압축
- [Side question command (/btw)](https://antigravity.google/docs/commands/btw/): 별도 질문
- [Goal command (/goal)](https://antigravity.google/docs/commands/goal/): 목표 기반 작업
- [Task groups](https://antigravity.google/docs/tools/): 하위 작업·진행 상태
- [Allowlist and denylist](https://antigravity.google/docs/ide/allowlist-denylist/): 허용·거부 목록
- [Browser recordings](https://antigravity.google/docs/ide/browser-recordings/): 브라우저 기록

### SDK·인증·운영
- [Personas and instructions](https://antigravity.google/docs/sdk/personas/): SDK 페르소나·지침
- [Tools and skills](https://antigravity.google/docs/sdk/tools/): SDK 도구·스킬
- [Subagents](https://antigravity.google/docs/sdk/subagents/): SDK 하위 에이전트
- [Local models](https://antigravity.google/docs/sdk/local-models/): 로컬 모델
- [Models and configuration](https://antigravity.google/docs/sdk/models/): 모델 설정
- [Streaming and multimodal](https://antigravity.google/docs/sdk/streaming/): 스트리밍·멀티모달
- [Observability, evals, and errors](https://antigravity.google/docs/sdk/observability/): 관측성·평가·오류
- [API reference](https://antigravity.google/docs/sdk/reference/): API 명세
- [Pay as you go with a Google Cloud project](https://antigravity.google/docs/pay-as-you-go/): Google Cloud 프로젝트 기반 종량제
- [Antigravity in Gemini Enterprise](https://antigravity.google/docs/enterprise/): 기업 인증·라이선스
- [Antigravity for Google Workspace accounts](https://antigravity.google/docs/workspace/): Workspace 계정 조건
- [Migrate from Cursor](https://antigravity.google/docs/migration/cursor/): Cursor 설정 이전
- [Migrating from Gemini CLI](https://antigravity.google/docs/cli/gcli-migration/): Gemini CLI 이전

## 7. 릴리스 및 전체 원문
- V5 기록 기준 App 2.38.0(12-03), IDE 2.10.0(12-04), Python SDK 0.1.24(11-16), CLI 공개 변경 기록 1.5.16(11-24). 실제 지원 기능은 설치 버전의 help 확인.
원문: [변경 기록](https://antigravity.google/docs/changelog.md) · [전체 색인](https://antigravity.google/llms.txt) · [사이트맵](https://antigravity.google/sitemap.xml)

> 범위: 공식 기술 기능과 제약 및 원문 탐색용 요약. V5의 문서별 조사 목록, 개인 환경 및 운영 전략은 제외했다. 추가 기능 항목은 문서 제목·소제목 기반이므로 전문 검증 결과로 해석하지 않는다. 정확한 API 스키마, 옵션, 인증·권한 및 최신 버전은 해당 공식 원문 참조.
