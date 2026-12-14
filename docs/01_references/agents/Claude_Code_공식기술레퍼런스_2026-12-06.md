# Anthropic Claude Code 공식 기술 레퍼런스

자료 기준: 2026-12-06 KST. 제공된 V5 공식 문서 조사본과 기존 통합 레퍼런스의 재편집본. 공식 원문 자체가 아니며 이번 편집에서 원문 전체를 다시 검증하지 않았다. 명령 예시는 실행 검증하지 않았다.

**검색 목차:** 1 실행·CLI | 2 지침·설정 | 3 에이전트·세션 | 4 외부 호출·프로토콜 | 5 자동화·보안 | 6 추가 기능·레퍼런스 | 7 릴리스·색인

## 1. 실행 · 명령어 (CLI, IDE, Cloud)
- 터미널, VS Code/JetBrains, Desktop, 웹·모바일에서 사용. 로컬 세션과 클라우드 세션의 실행 위치·권한·인증을 구분한다.
- `claude --version`, `claude --help`: 설치 버전 및 옵션 확인.
- `claude -p --permission-mode plan --output-format json "저장소 구조 설명"`: 비대화형 계획 모드 예시. 실시간 이벤트는 `stream-json`과 버전별 요구 옵션 확인.
- `claude agents`: 독립 세션 관리. Remote Control은 실행 중인 로컬 호스트에 연결하며, Projects/Cloud는 별도 클라우드 실행 경로다.
- 세션 복원, 백그라운드 세션 복귀와 클라우드 세션 공유는 별도 기능이다. [세션 관리](https://code.claude.com/docs/en/sessions.md) · [세션 공유](https://code.claude.com/docs/en/share-sessions.md)
- 실행 환경 추가 참조: [VS Code](https://code.claude.com/docs/en/vs-code.md), [Desktop](https://code.claude.com/docs/en/desktop.md), [Computer Use](https://code.claude.com/docs/en/computer-use.md).
원문: [CLI](https://code.claude.com/docs/en/cli-reference.md) · [Headless](https://code.claude.com/docs/en/headless.md) · [플랫폼](https://code.claude.com/docs/en/platforms.md) · [Remote Control](https://code.claude.com/docs/en/remote-control.md) · [Cloud](https://code.claude.com/docs/en/claude-code-on-the-web.md)

## 2. 지침 · 컨텍스트 · 설정 (CLAUDE.md, Memory)
- `CLAUDE.md`, `.claude/rules/`: 프로젝트 지침. Auto Memory: 자동 기억. `@AGENTS.md`: 공통 지침 가져오기. 2.1.277 이상은 조건부 AGENTS.md 직접 읽기 지원(기존 CLAUDE.md 존재 여부에 따라 달라짐).
- Skills: 반복 업무 및 전문 지침. Plugins: 구성 요소 배포·확장. Mods: 인터페이스와 이벤트 확장 관련 기능.
- 컨텍스트 압축, 프롬프트 캐싱, 모델 선택 및 사용량은 별도 설정·문서 참조.
- 프로젝트 지침과 자동 메모리는 목적이 다르다. 컨텍스트 압축 후 보존되는 정보와 프롬프트 캐시 무효화 조건은 각각 공식 문서에서 확인한다. [설정 디렉터리](https://code.claude.com/docs/en/claude-directory.md) · [도구 레퍼런스](https://code.claude.com/docs/en/tools-reference.md)
원문: [Memory](https://code.claude.com/docs/en/memory.md) · [설정](https://code.claude.com/docs/en/settings-reference.md) · [Skills](https://code.claude.com/docs/en/skills.md) · [Plugins](https://code.claude.com/docs/en/plugins/overview.md) · [Mods](https://code.claude.com/docs/en/plugins/mods/overview.md) · [컨텍스트](https://code.claude.com/docs/en/context-window.md) · [캐싱](https://code.claude.com/docs/en/prompt-caching.md) · [모델](https://code.claude.com/docs/en/model-config.md)

## 3. 에이전트 · 병렬 실행 · 세션 (Agents)
- Subagents: 상위 Claude가 전문 역할에 위임. Agent View: 독립 세션의 상태·입력·승인 관리.
- Agent Teams: 팀 리드, 팀원 메시지 및 공유 작업 목록. 실험 기능, 기본 비활성화. `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1` 활성화 조건.
- Dynamic Workflows: 스크립트 기반 다단계·병렬 실행. Projects: 관련 클라우드 세션 관리. Worktrees: Git 작업 공간 분리.
- Cross-session Messaging: Claude 세션 검색·메시지 전달. 네이티브 Windows 2.1.234 이상, 로컬 유휴·종료 알림 양쪽 2.1.236 이상. 수신 규칙·플랫폼·제공자 조건 적용. 다른 AI와 자동 호환되는 기능은 아니다.
원문: [병렬 작업](https://code.claude.com/docs/en/agents.md) · [Subagents](https://code.claude.com/docs/en/sub-agents.md) · [Agent View](https://code.claude.com/docs/en/agent-view.md) · [Teams](https://code.claude.com/docs/en/agent-teams.md) · [Workflows](https://code.claude.com/docs/en/workflows.md) · [Projects](https://code.claude.com/docs/en/claude-projects.md) · [Messaging](https://code.claude.com/docs/en/cross-session-messaging.md) · [Worktrees](https://code.claude.com/docs/en/worktrees.md) · [세션](https://code.claude.com/docs/en/sessions.md)

## 4. 외부 호출 · 통신 (Agent SDK, MCP, Channels)
- Headless CLI: 외부 프로세스 요청 및 JSON 결과 수집. Python/TypeScript Agent SDK: 에이전트 루프, 세션 생성·재개·분기, 스트리밍, 구조화 출력, 사용자 승인, 도구·하위 에이전트.
- SessionStore: 외부 저장소에 세션 기록 보관·복원. 파일 상태나 실행 중인 프로세스 자체의 이전과는 다르다.
- MCP: 외부 도구·데이터 연결. Channels: MCP 기반 외부 이벤트를 실행 중인 세션에 전달하는 연구 프리뷰.
- SDK 인증·사용량·호스팅 조건은 모델 API 직접 호출과 구분한다. 첨부 자료는 ACP/A2A 네이티브 상호 호환을 확인하지 않는다.
- Python SDK는 `query()`와 `ClaudeSDKClient`를 구분한다. 단일 질의와 지속적인 상호작용의 API가 다르므로 입력 방식·승인 콜백·세션 관리 계약을 확인한다. [Python](https://code.claude.com/docs/en/agent-sdk/python.md) · [TypeScript](https://code.claude.com/docs/en/agent-sdk/typescript.md)
- SDK 호스팅은 자식 프로세스 및 로컬 디스크 상태를 고려해야 한다. TypeScript SDK V2 session API는 제거된 기능으로 기록되어 있다. [호스팅](https://code.claude.com/docs/en/agent-sdk/hosting.md) · [V2 제거](https://code.claude.com/docs/en/agent-sdk/typescript-v2-preview.md) · [보안 배포](https://code.claude.com/docs/en/agent-sdk/secure-deployment.md)
- Channels와 Cross-session Messaging은 외부 이벤트 수신과 Claude 세션 간 통신이라는 서로 다른 기능이다. 인증·수신 허용·실행 중인 세션 조건을 각각 확인한다.
원문: [SDK](https://code.claude.com/docs/en/agent-sdk/overview.md) · [세션 저장](https://code.claude.com/docs/en/agent-sdk/session-storage.md) · [스트리밍 입력](https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode.md) · [MCP](https://code.claude.com/docs/en/mcp.md) · [Channels](https://code.claude.com/docs/en/channels-reference.md) · [인증](https://code.claude.com/docs/en/authentication.md)

## 5. 자동화 · 보안 · 검증 (Hooks, Permissions, CI)
- Hooks: `PreToolUse`, `PostToolUse`, `Stop`, `Interrupt` 등 이벤트 기반 자동화. 권한 모드, 도구 허용 규칙, 샌드박스, 조직 관리 설정은 별개다.
- Goal: 완료 조건 기반 지속 작업. Scheduled tasks/Routines: 예약 실행(로컬/클라우드 조건 구분).
- GitHub Actions/GitLab CI, Code Review, PR Steward, Claude Approvals: 개발 자동화·PR 검토·승인. 플러그인 및 Hooks는 실행 권한과 출처 확인.
- PR 관련 기능: Code Review는 문제 탐지, PR Steward는 수정 추진, Claude Approvals는 정책 기반 승인에 초점이 있다. [PR Steward](https://code.claude.com/docs/en/pr-steward.md) · [승인 정책](https://code.claude.com/docs/en/approvals-policy.md)
- 클라우드 환경 변수·자가 호스팅 실행기·세션 신원 검증은 별도 설정 범위다. [클라우드 환경](https://code.claude.com/docs/en/cloud-environments.md) · [자가 호스팅](https://code.claude.com/docs/en/self-hosted-environments-reference.md)
원문: [Hooks](https://code.claude.com/docs/en/hooks.md) · [권한](https://code.claude.com/docs/en/permission-modes.md) · [Goal](https://code.claude.com/docs/en/goal.md) · [예약](https://code.claude.com/docs/en/scheduled-tasks.md) · [Routines](https://code.claude.com/docs/en/routines.md) · [CI](https://code.claude.com/docs/en/github-actions.md) · [Review](https://code.claude.com/docs/en/code-review.md) · [Approvals](https://code.claude.com/docs/en/approvals.md)

## 6. 추가 기능 · 레퍼런스

아래는 V5의 공식 문서 제목 및 소제목에서 확인되는 추가 기능 영역이다. 세부 동작·지원 조건은 원문 참조.

### 실행·확장·작업 검증
- [Checkpointing](https://code.claude.com/docs/en/checkpointing.md): 파일 변경 되돌리기
- [Commands](https://code.claude.com/docs/en/commands.md): 슬래시 명령 레퍼런스
- [Environment variables](https://code.claude.com/docs/en/env-vars.md): 환경 변수
- [Interactive mode](https://code.claude.com/docs/en/interactive-mode.md): 대화형 입력·단축키
- [Share session output as artifacts](https://code.claude.com/docs/en/artifacts.md): 세션 결과 공유
- [Launch sessions from links](https://code.claude.com/docs/en/deep-links.md): 링크를 통한 세션 실행
- [Set up Claude Code in a monorepo or large codebase](https://code.claude.com/docs/en/large-codebases.md): 대형 저장소 설정
- [Escalate hard decisions with the advisor tool](https://code.claude.com/docs/en/advisor.md): Advisor 자문
- [Run tool calls from code with Code Mode](https://code.claude.com/docs/en/code-mode.md): 코드 기반 도구 호출
- [Find bugs with ultrareview](https://code.claude.com/docs/en/ultrareview.md): 다중 검토
- [Configure the sandboxed Bash tool](https://code.claude.com/docs/en/sandboxing.md): Bash 샌드박스
- [Error reference](https://code.claude.com/docs/en/errors.md): 오류 레퍼런스

### SDK·운영·조직 관리
- [Send messages to a running agent](https://code.claude.com/docs/en/agent-sdk/streaming-vs-single-mode.md): 실행 중 에이전트에 메시지 전달
- [Handle approvals and user input](https://code.claude.com/docs/en/agent-sdk/user-input.md): 승인 및 사용자 입력
- [Get structured output from agents](https://code.claude.com/docs/en/agent-sdk/structured-outputs.md): 구조화 출력
- [Scale to many tools with tool search](https://code.claude.com/docs/en/agent-sdk/tool-search.md): 도구 검색
- [Give Claude custom tools](https://code.claude.com/docs/en/agent-sdk/custom-tools.md): 사용자 정의 도구
- [Track cost and usage](https://code.claude.com/docs/en/agent-sdk/cost-tracking.md): 비용·사용량
- [Observability with OpenTelemetry](https://code.claude.com/docs/en/agent-sdk/observability.md): OpenTelemetry 관측성
- [Rewind file changes with checkpointing](https://code.claude.com/docs/en/agent-sdk/file-checkpointing.md): SDK 체크포인트
- [Plugin manifest reference](https://code.claude.com/docs/en/plugins/manifest-reference.md): 플러그인 명세
- [Plugin security and trust](https://code.claude.com/docs/en/plugins/security.md): 플러그인 신뢰
- [Deploy managed settings](https://code.claude.com/docs/en/managed-settings.md): 관리 설정
- [Control MCP server access for your organization](https://code.claude.com/docs/en/managed-mcp.md): 조직 MCP 접근 제어
- [Run Claude Code through a gateway](https://code.claude.com/docs/en/gateways.md): 게이트웨이
- [Claude Code on Amazon Bedrock](https://code.claude.com/docs/en/amazon-bedrock.md): Bedrock
- [Claude Code on Google Cloud's Agent Platform](https://code.claude.com/docs/en/google-vertex-ai.md): Google Cloud
- [Claude Code on Microsoft Foundry](https://code.claude.com/docs/en/microsoft-foundry.md): Foundry
- [Data usage](https://code.claude.com/docs/en/data-usage.md): 데이터 사용
- [Zero data retention](https://code.claude.com/docs/en/zero-data-retention.md): 데이터 보존 조건

## 7. 릴리스 및 전체 원문
- V5 기록 기준 2.1.337 (2026-12-04): Auto mode가 동작을 확인할 수 없으면 Headless/SDK 오류 결과 및 종료 코드 1. 2.1.335: Interrupt Hook, 2.1.336: Remote Control 팀원 승인 대응 개선.
- 2.1.335(12-03): 유료 플랜에서 `claude mcp add --web`로 원격 MCP 서버를 웹 커넥터에 추가. 2.1.336(12-03): Auto mode Bash/PowerShell 검토 확대. 2.1.337(12-04): Git 주소 플러그인 설치, Agent View 진입 및 Windows 셸 개선. 오류 처리 시 `is_error`와 종료 코드를 함께 확인한다.
원문: [변경 기록](https://code.claude.com/docs/en/changelog.md) · [전체 색인](https://code.claude.com/docs/llms.txt) · [SDK Python](https://code.claude.com/docs/en/agent-sdk/python.md) · [SDK TypeScript](https://code.claude.com/docs/en/agent-sdk/typescript.md)

> 범위: 공식 기술 기능과 제약 및 원문 탐색용 요약. V5의 문서별 조사 목록, 개인 환경 및 운영 전략은 제외했다. 추가 기능 항목은 문서 제목·소제목 기반이므로 전문 검증 결과로 해석하지 않는다. 정확한 API 스키마, 옵션, 인증·권한 및 최신 버전은 해당 공식 원문 참조.
