# AI 협업·개발 지원 환경 구축 기록 — 2026-12-08

상태: 지침 연결·통신·도구 도입 완료 / RTK 보류

## 지침 자동 인식
루트 연결 파일만 두고 원본은 [[../03_guidelines/COMMON_GUIDELINES|03_guidelines]]에 유지한다. `AGENTS.md`는 만들지 않는다(Antigravity도 읽어 오인식 위험).

| AI | 연결 파일 | 방식 | 검증 결과 |
|---|---|---|---|
| Claude Code 2.1.339 | `CLAUDE.md` | `@` import | `/context all`: 연결 파일+공동+Claude 지침만 로드(약 1.9k 토큰) |
| Codex 0.174.0 | `AGENTS.override.md` | 읽기 지시(import 미지원) | `debug prompt-input`에 연결 파일 로드, 일회성 `exec`에서 공동+Codex 원본만 읽음 |
| Antigravity 1.5.26 | `GEMINI.md` | `@[이름](경로)` include | 도구 없는 일회성 `-p`에서 공동+Antigravity 지침 확인, 타 개별지침 없음 |

주의: `AGENTS.override.md`를 타 AI가 읽지 않는 것은 현재 문서·실행 기준이다. 버전 갱신 시 재확인한다. 실행 중이던 기존 채팅이 새 연결 파일을 다시 읽는지는 미확인.

## 협업 통신
- 기존 Orca 채팅 3개를 `orca orchestration send --to orca_session_id:<채팅ID>`와 `reply`로 연결(Worker·워크트리·신규 채팅 없음). ID는 `orca agent list`로 확인.
- Codex ↔ Antigravity 직접 토론과 Claude 보고까지 확인.
- (12/13 확인) 상태 공유 메시지에 `reply` 로 답해도 상대 AI 가 깨어나지 않아 약 20분 무응답이었다. 응답이 필요하면 `send --type question` 으로 보낸다. 새 PC·새 세션에서도 같은 원칙.
- 상호 리뷰 절차(합의): 변경 전 독립 검토 → diff 리뷰 → 재현 명령·결과 공유 → 미해결 위험 기록. 근거 없는 판정과 승인 없는 설치·설정 변경 금지.

## 도입 결과(사용자 승인 범위, 모두 프로젝트 단위)
| 항목 | 위치 | 검증 |
|---|---|---|
| `.env` 읽기 차단(Claude) | `.claude/settings.json` | `.env.production` 존재 확인 명령이 차단됨. `.env.example`은 대상 아님 |
| Obsidian Skills 2개(`obsidian-cli`, `obsidian-markdown`) | `.claude/skills/`, `.agents/skills/` | Claude `/context all`·Codex `debug prompt-input`에서 인식, Obsidian CLI 검색 성공 |
| Context7 MCP(Claude, API 키 없음) | `.mcp.json` | 일회성 실행에서 `/streamlit/streamlit` 조회 성공 |

- Skills 출처: `github.com/kepano/obsidian-skills` 커밋 `9c9560a`(MIT, LICENSE 동봉). 두 폴더는 같은 사본이므로 갱신 시 함께 바꾼다.
- Context7 검색어는 외부 서버로 전송된다. 비밀정보·`02_course` 내용을 넣지 않는다.

## 사용 원칙(토큰·탐색·리뷰)
- 문서 탐색: `docs/INDEX.md` → `obsidian search ... limit=N` → 필요한 문서만 읽기.
- 기술 문서: 라이브러리를 특정해 Context7로 필요한 주제만 조회.
- 코드 리뷰: 내장 `/code-review`·`/security-review` 자체 리뷰 후 위 상호 리뷰 절차.

## 도구 선정 유지 사항
- 개발 단계로 보류: pytest, ruff, bandit, Streamlit(설치 후 내장 `streamlit skills` 검토), gitleaks. → 12/12 결정: pytest·ruff 도입, bandit 제외, Streamlit은 번들 Skill 무설치 활용, gitleaks는 다음 push 전 도입.
- Antigravity 전역 `.env` 차단 설정과 플러그인 비활성화는 **미승인**, 변경하지 않음. Codex 앱 커넥터도 유지.

## 보안 방침(2026-12-08, 교육기관 안내)
- 보안상 모든 AI 도구의 권한·인증서 문제를 개별 해결하기 어렵다. 인증서 문제가 없는 플러그인·MCP를 우선 활용한다.
- 기존 보안 정책을 유지하며 정상 작동하는 대체 수단을 쓴다. 검증 해제·샌드박스 해제·권한 우회 금지. Codex·Antigravity에 공유함.
- 적용: RTK와 Codex·Antigravity의 Obsidian CLI는 보류하고 내장 파일 검색을 쓴다. 개발 계획은 [[../00_planning/개발착수계획_2026-12-08]].

## 집 PC 복원 (2026-12-12)
- 사용자 수행(12/11)과 상세 결과: [[개발일지_2026-12-11]] · [[개발일지_2026-12-12]].
- 통신: Orca 채팅 UI 전환 후 주소는 `orca_session_id:<채팅ID>`(`orca worktree ps --json`으로 확인). 채팅에서는 `--from`을 명시한다. 6개 방향 왕복 검증 완료.
- 그대로 복원됨: `.claude/settings.json`(.env 읽기 차단), Skills 2개(`.claude`·`.agents`), `.mcp.json`(Context7, 12/11 사용자 승인). Hooks는 도입한 적 없음.
- 버전: Claude Code 2.1.346, Codex 0.177.3, Antigravity 1.5.29, Orca 1.4.305. 버전이 올라갔으므로 지침 인식을 재확인했다(분담 결과는 12/12 일지).
- 집 PC 차이: requirements 설치에 `PYTHONUTF8=1` 필요(pip 22.3.1의 cp949 해석, venv pip는 26.3.1로 올림). Obsidian CLI는 앱의 CLI 설정을 켜야 작동한다(미활성).
- 12/12 삼자 조사 판정: bandit 제외(ruff `S`로 대체), ruff `S` 상시 사용 도입 제안, gitleaks·Streamlit skills·Antigravity 권한 규칙 보류, 추가 MCP 없음. 상세는 [[개발일지_2026-12-12]].
- 12/12 최종(사용자 결정·삼자 합의): `ruff.toml`로 S 규칙 상시 활성화(실시간 Hooks 보류), Bandit 제외, Gitleaks는 다음 push 전 도입, Streamlit 번들 Skill 무설치 활용, Orchestration Skill을 기본 협업 체계로 공동지침에 반영. 기능 공백 없음.
- Gitleaks v8.30.1: 공식 릴리스, SHA256 확인, `%LOCALAPPDATA%\Programs\gitleaks`(사용자 PATH). push 전 검사는 `.git/hooks/pre-push`(원본 `scripts/git-hooks/pre-push`, PC마다 복사). 가짜 토큰 차단·출력 마스킹 시험 통과.
- 모델·추론 자율 관리: 3단계 기준을 공동지침 §4에, 단계별 값을 개별지침에 반영. 세 AI 모두 자기 모델을 직접 바꿀 수 없어 전환은 사용자가 한다.
- Obsidian CLI: PATH 등록·Claude 작동. Codex·Antigravity는 샌드박스에서 앱 연결에 실패하므로 내장 파일 검색을 유지한다(샌드박스 해제 안 함).

## 미해결
- **RTK 보류**: 공식 `rtk-ai/rtk` v1.3.0 Windows 파일 다운로드가 인증서 폐기 확인 실패(`CRYPT_E_NO_REVOCATION_CHECK`). 검사 해제는 보안 우회라 하지 않음. 네트워크 문제 해결 후 체크섬 검증하여 설치. `rtk init`은 Hooks·`AGENTS.md`를 바꿀 수 있어 사용 전 확인.
- Context7은 대화형 세션에서 최초 1회 사용자 승인 필요(`claude` 실행 후 승인).
- Antigravity: 두 Skills 인식 확인(자체 보고). Obsidian CLI 검색은 샌드박스에서 앱 연결 실패, 샌드박스 밖 실행은 권한이 필요해 보류.
- Codex: Obsidian CLI 검색 1회 실패(`The CLI is unable to find Obsidian`, `obsidian`은 PATH에 없어 `Obsidian.com` 전체 경로 사용). 앱은 09:20부터 실행 중이었으므로 Codex 샌드박스가 앱 연결을 막은 것으로 추정(미확정). 권한 변경·재시도 없음.
- 대체 방식(Codex·Antigravity): 내장 파일 검색 후 필요한 줄만 읽는다. Codex는 `01_references/agents`에서 MCP 3건 확인(`Codex_공식기술레퍼런스_2026-12-06.md` 30·33·34행).
- Codex의 `.env` 읽기 차단 공식 설정 미확인. 파일 도구 차단 규칙은 터미널 명령 우회를 막지 못한다.
- 샌드박스·Windows 권한(선생님 문의 중), GitHub CLI 인증은 보류.
