"""AI 역사학 연구실 — 시연용 Streamlit 웹 화면 (계약 §4 기준).

[역할]
연구실장(사용자)이 웹 브라우저에서 토큰으로 로그인하고, 다중 연구 대화를 만들며,
질문 → 계획 → HITL ① → 1차 연구 → HITL ② → 2차 연구 → HITL ③ → 보고서 → 연구 지식 검증
전체 흐름을 제어·열람하는 화면이다.

[흐름과 원리]
1. 화면은 DB나 AI 회사 서버에 직접 붙지 않고, 오직 백엔드(FastAPI) HTTP API만 호출한다.
2. 로그인 토큰과 3사 LLM API 키는 브라우저 현재 세션 메모리(st.session_state)에만 머물며
   파일·DB에 저장하지 않는다. LLM 키는 실행 시작·HITL 승인 요청 헤더로만 전달한다.
3. 연구가 실행 중(`queued`/`running`)이면 2.5초마다 상태를 다시 조회(폴링)해 화면을 갱신한다.
4. 네트워크 오류·타임아웃 시 내부 서버 주소나 예외 원문을 노출하지 않고 쉬운 한글 안내만 보인다.

로컬 실행(프로젝트 루트에서):
    .venv\\Scripts\\python.exe -m streamlit run frontend\\streamlit_app.py
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

# 백엔드 기본 주소 및 타임아웃(Render 무료 절전·Layerbase DB 깨어남 시간을 고려해 45초로 설정)
DEFAULT_API_BASE_URL = "http://127.0.0.1:9000"
DEFAULT_TIMEOUT_SECONDS = 45.0
HEALTH_TIMEOUT_SECONDS = 45.0
DB_HEALTH_TIMEOUT_SECONDS = 45.0
POLL_INTERVAL_SECONDS = 2.5

KST = timezone(timedelta(hours=9))


def to_kst(value: str | None, date_only: bool = False) -> str:
    """서버가 준 UTC 시각(시간대 표시 없는 ISO 글)을 KST 로 바꿔 보여 준다. 읽을 수 없으면 '-'."""
    try:
        moment = datetime.fromisoformat(value or "")
    except (TypeError, ValueError):
        return "-"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    local = moment.astimezone(KST)
    if date_only:
        return f"{local:%Y-%m-%d} (일지 날짜, 시각 미확인)"
    return f"{local:%Y-%m-%d %H:%M} KST"


def dev_time_label(row: dict) -> str:
    """개발 기록 한 줄의 시각 표시. 일지 날짜와 '적은 시각'을 섞지 않는다."""
    label = to_kst(row.get("time"), row.get("date_only", False))
    if row.get("date_only") and row.get("recorded_at"):
        return f"{label.split(' (')[0]} (일지 날짜) · {to_kst(row['recorded_at'])} Orca에서 확인한 쓰기"
    return label


# 화면 표시용 한국어 라벨 사전
STAGE_LABELS = {
    "planning": "연구 계획 수립",
    "research1": "1차 자율 협업 연구",
    "research2": "2차 심층 반론·검증",
    "report": "보고서 초안 작성",
}
HITL_STAGE_TITLES = {
    "planning": "HITL ① — 연구 계획 승인",
    "research1": "HITL ② — 1차 연구 중간 검토",
    "research2": "HITL ③ — 최종 논지 검토",
}
STATUS_LABELS = {
    "queued": "대기 중",
    "running": "연구 진행 중",
    "waiting_hitl": "연구실장 검토 대기",
    "succeeded": "완료",
    "failed": "오류 발생",
    "cancelled": "중단됨",
}
ACTOR_LABELS = {
    "claude": "Claude (책임연구원·조율)",
    "gpt": "GPT (선임연구원·심층 분석)",
    "gemini": "Gemini (연구원·자료 탐색)",
    "user": "인간 연구실장",
    "system": "시스템",
}
ACCESS_LABELS = {
    "metadata": "서지만(원문 미열람)",
    "abstract": "초록 열람",
    "fulltext": "원문·본문 발췌 열람",
    "restricted": "접근 제한",
}
PROVIDER_DISPLAY = {
    "anthropic": "Anthropic (Claude)",
    "openai": "OpenAI (GPT)",
    "google": "Google (Gemini)",
}


def _read_secret_api_url() -> str | None:
    """Streamlit Cloud Secrets에서 API_BASE_URL을 안전하게 읽는다."""
    try:
        value = st.secrets.get("API_BASE_URL")
    except (StreamlitSecretNotFoundError, KeyError, FileNotFoundError, RuntimeError):
        return None
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned or None


def resolve_api_base_url() -> tuple[str | None, str]:
    """백엔드 기본 주소와 설정 출처를 우선순위(Secrets → 환경 변수 → 로컬 기본값)로 찾는다."""
    secret_url = _read_secret_api_url()
    if secret_url:
        raw_url = secret_url
        source_label = "Streamlit Secrets"
    else:
        env_url = (os.getenv("API_BASE_URL") or "").strip()
        if env_url:
            raw_url = env_url
            source_label = "환경 변수"
        else:
            raw_url = DEFAULT_API_BASE_URL
            source_label = "로컬 기본값"

    cleaned = raw_url.strip().rstrip("/")
    if not cleaned or any(ch.isspace() for ch in cleaned):
        return None, source_label

    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None, source_label
    # 토큰·접속 코드가 암호화 없이 나가지 않게, http 는 내 PC(루프백) 주소만 허용한다
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
        return None, source_label

    return cleaned, source_label


def build_headers(
    token: str | None = None,
    llm_keys: dict[str, str] | None = None,
) -> dict[str, str]:
    """인증 토큰과 3사 LLM API 키(필요한 요청에만)를 HTTP 헤더 사전으로 만든다."""
    headers: dict[str, str] = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    if llm_keys:
        key_map = {
            "anthropic": "X-Anthropic-Key",
            "openai": "X-OpenAI-Key",
            "google": "X-Google-Key",
        }
        for provider, header_name in key_map.items():
            val = (llm_keys.get(provider) or "").strip()
            if val:
                headers[header_name] = val
    return headers


def api_request(
    method: str,
    base_url: str,
    path: str,
    *,
    token: str | None = None,
    llm_keys: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    client: httpx.Client | None = None,
) -> tuple[Any | None, str | None, int | None]:
    """백엔드 API를 호출해 (응답 JSON, 한글 오류 안내, HTTP 상태코드)를 돌려준다.

    [보안] 내부 주소·예외 원문·헤더 비밀값은 어떤 경우에도 오류 안내에 포함하지 않는다.
    """
    url = f"{base_url}{path}"
    headers = build_headers(token=token, llm_keys=llm_keys)
    try:
        if client is not None:
            response = client.request(
                method,
                url,
                headers=headers,
                json=json_body,
                timeout=timeout,
            )
        else:
            response = httpx.request(
                method,
                url,
                headers=headers,
                json=json_body,
                timeout=timeout,
                follow_redirects=False,
            )
    except httpx.TimeoutException:
        return (
            None,
            (
                "응답 시간이 초과되었습니다. 클라우드 서버가 깨어나는 중일 수 있으니 "
                "잠시 후 다시 시도해 주세요."
            ),
            None,
        )
    except httpx.ConnectError:
        return (
            None,
            "백엔드 서버에 연결할 수 없습니다. 서버 실행 상태와 연결 설정을 확인해 주세요.",
            None,
        )
    except httpx.RequestError:
        return (
            None,
            "서버와 통신하는 중 네트워크 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
            None,
        )

    if response.status_code >= 400:
        server_detail = ""
        try:
            err_json = response.json()
            if isinstance(err_json, dict) and isinstance(err_json.get("detail"), str):
                server_detail = err_json["detail"].strip()[:120]
        except ValueError:
            server_detail = ""
        defaults = {
            401: "인증이 필요하거나 토큰이 올바르지 않습니다. 다시 로그인해 주세요.",
            403: "접근 권한이 없습니다. 접근 암호 또는 계정 상태를 확인해 주세요.",
            404: "요청한 항목을 찾을 수 없거나 서버에서 비활성화된 기능입니다.",
        }
        fallback = defaults.get(
            response.status_code,
            "요청 처리 중 서버 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
        )
        return None, server_detail or fallback, response.status_code

    try:
        data = response.json()
    except ValueError:
        return (
            None,
            "서버 응답 형식이 예상과 다릅니다. 서버 배포 상태를 확인해 주세요.",
            response.status_code,
        )
    return data, None, response.status_code


# --- 계약 §4 엔드포인트 래퍼 함수(단위·모의 시험에서도 직접 호출) ---


def check_backend_health(
    base_url: str, *, client: httpx.Client | None = None
) -> dict[str, str]:
    """GET /health로 백엔드 서버 생존 여부를 확인한다."""
    data, err, _ = api_request(
        "GET", base_url, "/health", timeout=HEALTH_TIMEOUT_SECONDS, client=client
    )
    if err or not isinstance(data, dict):
        return {
            "state": "error",
            "label": "연결 실패",
            "detail": err or "백엔드 서버에 연결할 수 없습니다.",
        }
    if data.get("status") == "ok":
        return {"state": "ok", "label": "정상", "detail": "백엔드 서버가 정상 응답했습니다."}
    return {
        "state": "error",
        "label": "비정상 응답",
        "detail": "백엔드 상태 값이 예상과 다릅니다.",
    }


def check_db_health(
    base_url: str,
    token: str | None = None,
    *,
    client: httpx.Client | None = None,
) -> dict[str, dict[str, str]]:
    """GET /health/db(인증 필요)로 개발팀·연구팀 DB 연결 상태를 확인한다."""
    team_names = {"dev": "개발팀 DB", "research": "연구팀 DB"}
    data, err, _ = api_request(
        "GET",
        base_url,
        "/health/db",
        token=token,
        timeout=DB_HEALTH_TIMEOUT_SECONDS,
        client=client,
    )
    if err or not isinstance(data, dict):
        fallback = {
            "state": "error",
            "label": "확인 불가",
            "detail": err or "데이터베이스 상태를 확인할 수 없습니다.",
        }
        return {"dev": fallback, "research": fallback}

    results: dict[str, dict[str, str]] = {}
    for team, display_name in team_names.items():
        status = data.get(team)
        if status == "ok":
            results[team] = {
                "state": "ok",
                "label": "정상",
                "detail": f"{display_name} 연결과 기본 조회가 정상입니다.",
            }
        elif status == "error":
            results[team] = {
                "state": "error",
                "label": "연결 오류",
                "detail": f"{display_name}에 연결할 수 없습니다. 설정과 상태를 확인해 주세요.",
            }
        else:
            results[team] = {
                "state": "error",
                "label": "확인 불가",
                "detail": f"{display_name} 상태 응답 형식이 올바르지 않습니다.",
            }
    return results


def fetch_config(
    base_url: str, *, client: httpx.Client | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """GET /config로 모의 모드·접근 암호 필요 여부·개발팀 탭·허용 모델 목록을 가져온다."""
    data, err, _ = api_request("GET", base_url, "/config", client=client)
    if err or not isinstance(data, dict):
        return None, err or "서버 설정을 불러오지 못했습니다."
    return data, None


def issue_token(
    base_url: str,
    display_name: str = "",
    access_code: str = "",
    *,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """POST /auth/issue로 새 연구 사용자 토큰과 복구 코드를 발급받는다."""
    payload: dict[str, Any] = {}
    if display_name.strip():
        payload["display_name"] = display_name.strip()
    if access_code.strip():
        payload["access_code"] = access_code.strip()
    data, err, _ = api_request(
        "POST", base_url, "/auth/issue", json_body=payload, client=client
    )
    if err or not isinstance(data, dict):
        return None, err or "토큰 발급에 실패했습니다."
    return data, None


def recover_token(
    base_url: str,
    recovery_code: str,
    access_code: str = "",
    *,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """POST /auth/recover로 복구 코드를 사용해 새 토큰을 재발급한다."""
    payload: dict[str, Any] = {"recovery_code": recovery_code.strip()}
    if access_code.strip():
        payload["access_code"] = access_code.strip()
    data, err, _ = api_request(
        "POST", base_url, "/auth/recover", json_body=payload, client=client
    )
    if err or not isinstance(data, dict):
        return None, err or "토큰 복구에 실패했습니다."
    return data, None


def fetch_me(
    base_url: str, token: str, *, client: httpx.Client | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """GET /me로 현재 토큰의 유효성과 사용자 정보를 확인한다."""
    data, err, _ = api_request("GET", base_url, "/me", token=token, client=client)
    if err or not isinstance(data, dict):
        return None, err or "사용자 정보를 확인하지 못했습니다."
    return data, None


def list_chats(
    base_url: str, token: str, *, client: httpx.Client | None = None
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """GET /chats로 사용자의 연구 대화방 목록을 가져온다."""
    data, err, _ = api_request("GET", base_url, "/chats", token=token, client=client)
    if err or not isinstance(data, list):
        return None, err or "대화 목록을 불러오지 못했습니다."
    return data, None


def create_chat(
    base_url: str, token: str, title: str, *, client: httpx.Client | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """POST /chats로 새 연구 대화방을 만든다."""
    data, err, _ = api_request(
        "POST", base_url, "/chats", token=token, json_body={"title": title.strip()}, client=client
    )
    if err or not isinstance(data, dict):
        return None, err or "새 대화를 만들지 못했습니다."
    return data, None


def list_runs(
    base_url: str, token: str, chat_id: str, *, client: httpx.Client | None = None
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """GET /chats/{chat_id}/runs로 선택한 대화방의 연구 실행 목록을 가져온다."""
    data, err, _ = api_request(
        "GET", base_url, f"/chats/{chat_id}/runs", token=token, client=client
    )
    if err or not isinstance(data, list):
        return None, err or "연구 실행 목록을 불러오지 못했습니다."
    return data, None


def start_run(
    base_url: str,
    token: str,
    chat_id: str,
    question: str,
    models: dict[str, str] | None,
    llm_keys: dict[str, str],
    *,
    request_key: str | None = None,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """POST /chats/{chat_id}/runs로 새 연구를 시작한다(LLM 키는 헤더로만 전달)."""
    payload: dict[str, Any] = {
        "question": question.strip(),
        "request_key": request_key or uuid.uuid4().hex,
    }
    if models:
        payload["models"] = models
    data, err, _ = api_request(
        "POST",
        base_url,
        f"/chats/{chat_id}/runs",
        token=token,
        llm_keys=llm_keys,
        json_body=payload,
        client=client,
    )
    if err or not isinstance(data, dict):
        return None, err or "연구를 시작하지 못했습니다."
    return data, None


def get_run(
    base_url: str, token: str, run_id: str, *, client: httpx.Client | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """GET /runs/{run_id}로 연구 실행 상세·진행 상태·자료·보고서를 조회한다."""
    data, err, _ = api_request(
        "GET", base_url, f"/runs/{run_id}", token=token, client=client
    )
    if err or not isinstance(data, dict):
        return None, err or "연구 진행 상태를 불러오지 못했습니다."
    return data, None


def submit_decision(
    base_url: str,
    token: str,
    run_id: str,
    request_id: str,
    version: int,
    decision: str,
    comment: str,
    llm_keys: dict[str, str],
    *,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """POST /runs/{run_id}/decision으로 HITL 결정을 제출한다(계약 4필드만 전송)."""
    payload = {
        "request_id": request_id,
        "version": int(version),
        "decision": decision,
        "comment": comment.strip(),
    }
    data, err, _ = api_request(
        "POST",
        base_url,
        f"/runs/{run_id}/decision",
        token=token,
        llm_keys=llm_keys,
        json_body=payload,
        client=client,
    )
    if err or not isinstance(data, dict):
        return None, err or "검토 결정을 반영하지 못했습니다."
    return data, None


def list_knowledge(
    base_url: str, token: str, *, client: httpx.Client | None = None
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """GET /knowledge로 축적된 연구 지식 목록을 가져온다."""
    data, err, _ = api_request(
        "GET", base_url, "/knowledge", token=token, client=client
    )
    if err or not isinstance(data, list):
        return None, err or "연구 지식 목록을 불러오지 못했습니다."
    return data, None


def verify_knowledge(
    base_url: str,
    token: str,
    item_id: int | str,
    verdict: str,
    memo: str,
    *,
    client: httpx.Client | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """POST /knowledge/{id}/verify로 연구 지식의 검증 상태와 메모를 기록한다."""
    data, err, _ = api_request(
        "POST",
        base_url,
        f"/knowledge/{item_id}/verify",
        token=token,
        json_body={"verdict": verdict, "memo": memo.strip()},
        client=client,
    )
    if err or not isinstance(data, dict):
        return None, err or "지식 검증 기록에 실패했습니다."
    return data, None


def fetch_dev_summary(
    base_url: str, token: str, *, client: httpx.Client | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    """GET /dev/summary(서버 dev_view=true일 때만)로 개발팀 기록 요약을 조회한다."""
    data, err, _ = api_request(
        "GET", base_url, "/dev/summary", token=token, client=client
    )
    if err or not isinstance(data, dict):
        return None, err or "개발팀 기록 요약을 불러오지 못했습니다."
    return data, None


# --- 화면 렌더링 구간 ---


def _init_session_state() -> None:
    """세션 상태 기본값을 초기화한다(토큰·API 키는 이 브라우저 세션 메모리에만 유지)."""
    defaults: dict[str, Any] = {
        "auth_token": "",
        "user_info": None,
        "issued_credentials": None,
        "selected_chat_id": None,
        "selected_run_id": None,
        "llm_keys": {"anthropic": "", "openai": "", "google": ""},
        "selected_models": {},
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _render_mode_badge(mock_llm: bool) -> None:
    """현재 서버가 모의 LLM 모드인지 실제 LLM 모드인지 눈에 띄게 표시한다."""
    if mock_llm:
        st.warning("모의 LLM 모드 — 외부 AI 호출 없이 예시 응답으로 흐름을 시연합니다.")
    else:
        st.info("실제 LLM 모드 — 사이드바에 입력한 API 키로 세 AI가 협업합니다.")


def _render_auth_screen(base_url: str, cfg: dict[str, Any]) -> None:
    """로그인 전 화면: 새 토큰 발급 / 기존 토큰 로그인 / 복구 코드 재발급."""
    st.title("AI 역사학 연구실")
    st.write(
        "인간 연구실장이 세 번의 핵심 결정(HITL)을 내리며 "
        "Claude·GPT·Gemini 연구팀과 함께 역사 사료를 탐색·토론·검증하는 연구 공간입니다."
    )
    _render_mode_badge(bool(cfg.get("mock_llm")))

    access_required = bool(cfg.get("access_code_required"))
    issued = st.session_state.get("issued_credentials")
    if issued:
        with st.container(border=True):
            st.success("새 토큰과 복구 코드가 발급되었습니다. 이 화면을 벗어나면 다시 볼 수 없습니다.")
            st.caption("아래 두 값을 안전한 개인 메모에 보관한 뒤 연구실로 들어가세요.")
            st.code(f"토큰: {issued.get('token', '')}\n복구 코드: {issued.get('recovery_code', '')}")
            if st.button("보관 완료 — 연구실 들어가기", type="primary"):
                st.session_state["auth_token"] = issued.get("token", "")
                st.session_state["issued_credentials"] = None
                st.rerun()

    tab_login, tab_issue, tab_recover = st.tabs(
        ["토큰으로 로그인", "새 토큰 발급", "복구 코드로 재발급"]
    )

    with tab_login, st.form("login_form"):
        token_input = st.text_input(
            "연구실 토큰",
            type="password",
            placeholder="발급받은 토큰을 붙여 넣으세요",
        )
        if st.form_submit_button("로그인", type="primary"):
            if not token_input.strip():
                st.error("토큰을 입력해 주세요.")
            else:
                user, err = fetch_me(base_url, token_input.strip())
                if err or not user:
                    st.error(err or "로그인에 실패했습니다.")
                else:
                    st.session_state["auth_token"] = token_input.strip()
                    st.session_state["user_info"] = user
                    st.rerun()

    with tab_issue, st.form("issue_form"):
        display_name = st.text_input("표시 이름 (선택)", placeholder="예: 역사학 연구실장")
        access_code = (
            st.text_input("접근 암호 (필수)", type="password")
            if access_required
            else ""
        )
        if st.form_submit_button("새 토큰 발급", type="primary"):
            if access_required and not access_code.strip():
                st.error("서버 접근 암호를 입력해 주세요.")
            else:
                data, err = issue_token(base_url, display_name, access_code)
                if err or not data:
                    st.error(err or "발급에 실패했습니다.")
                else:
                    st.session_state["issued_credentials"] = data
                    st.session_state["user_info"] = {
                        "user_id": data.get("user_id", ""),
                        "display_name": display_name.strip() or "연구실장",
                    }
                    st.rerun()

    with tab_recover, st.form("recover_form"):
        recovery_code = st.text_input(
            "복구 코드",
            type="password",
            placeholder="발급 시 보관한 복구 코드를 입력하세요",
        )
        access_code_r = (
            st.text_input("접근 암호 (필수)", type="password", key="recover_access")
            if access_required
            else ""
        )
        if st.form_submit_button("새 토큰 재발급", type="primary"):
            if not recovery_code.strip():
                st.error("복구 코드를 입력해 주세요.")
            elif access_required and not access_code_r.strip():
                st.error("서버 접근 암호를 입력해 주세요.")
            else:
                data, err = recover_token(base_url, recovery_code, access_code_r)
                if err or not data:
                    st.error(err or "복구에 실패했습니다.")
                else:
                    st.session_state["issued_credentials"] = data
                    st.rerun()


def _render_sidebar(
    base_url: str,
    source_label: str,
    cfg: dict[str, Any],
    token: str,
    chats: list[dict[str, Any]],
) -> None:
    """왼쪽 클래식 네이비 사이드바: 사용자·대화 목록·3사 키/모델·연결 상태."""
    user = st.session_state.get("user_info") or {}
    with st.sidebar:
        st.title("AI 역사학 연구실")
        st.caption(f"사용자: {user.get('display_name') or '연구실장'}")
        if cfg.get("mock_llm"):
            st.caption("상태: 모의 LLM 모드")
        if st.button("로그아웃", use_container_width=True):
            st.session_state["auth_token"] = ""
            st.session_state["user_info"] = None
            st.session_state["selected_chat_id"] = None
            st.session_state["selected_run_id"] = None
            st.rerun()

        st.divider()
        st.subheader("연구 대화")
        with st.form("new_chat_form", clear_on_submit=True):
            new_title = st.text_input("새 대화 제목", placeholder="예: 예송논쟁 사료 검토")
            if st.form_submit_button("+ 새 연구 대화", type="primary", use_container_width=True):
                if not new_title.strip():
                    st.error("대화 제목을 입력해 주세요.")
                else:
                    created, err = create_chat(base_url, token, new_title)
                    if err or not created:
                        st.error(err or "대화를 만들지 못했습니다.")
                    else:
                        st.session_state["selected_chat_id"] = created.get("id")
                        st.session_state["selected_run_id"] = None
                        st.rerun()

        if chats:
            chat_ids = [c["id"] for c in chats]
            chat_titles = {c["id"]: c.get("title") or "(제목 없음)" for c in chats}
            current_chat = st.session_state.get("selected_chat_id")
            if current_chat not in chat_ids:
                current_chat = chat_ids[0]
                st.session_state["selected_chat_id"] = current_chat
            chosen_chat = st.radio(
                "대화 목록",
                options=chat_ids,
                index=chat_ids.index(current_chat),
                format_func=lambda cid: chat_titles.get(cid, cid),
                label_visibility="collapsed",
            )
            if chosen_chat != st.session_state.get("selected_chat_id"):
                st.session_state["selected_chat_id"] = chosen_chat
                st.session_state["selected_run_id"] = None
                st.rerun()
        else:
            st.caption("아직 대화가 없습니다. 위에서 새 대화를 만들어 보세요.")

        st.divider()
        with st.expander("연구팀 API 키 · 모델 설정", expanded=not bool(cfg.get("mock_llm"))):
            st.caption("API 키는 이 브라우저 세션에만 머물며 서버 DB에 저장되지 않습니다.")
            st.caption("기본 모델은 연구 1건에 보통 0.1달러 안팎입니다(추정). 상위 모델은 수십 배까지 늘 수 있습니다.")
            models_cfg = cfg.get("models") or {}
            keys_state = st.session_state["llm_keys"]
            models_state = st.session_state["selected_models"]
            for provider in ("anthropic", "openai", "google"):
                label = PROVIDER_DISPLAY.get(provider, provider)
                keys_state[provider] = st.text_input(
                    f"{label} 키",
                    value=keys_state.get(provider, ""),
                    type="password",
                    key=f"key_input_{provider}",
                    disabled=bool(cfg.get("mock_llm")),
                )
                p_cfg = models_cfg.get(provider) or {}
                allowed = p_cfg.get("allowed") or []
                default_model = p_cfg.get("default") or (allowed[0] if allowed else "")
                if allowed:
                    cur = models_state.get(provider)
                    if cur not in allowed:
                        cur = default_model if default_model in allowed else allowed[0]
                    models_state[provider] = st.selectbox(
                        f"{label} 모델",
                        options=allowed,
                        index=allowed.index(cur),
                        key=f"model_select_{provider}",
                    )

        with st.expander("서버 · DB 연결 점검"):
            st.caption(f"연결 출처: {source_label}")
            if st.button("상태 확인", use_container_width=True, key="sidebar_health_btn"):
                b_res = check_backend_health(base_url)
                st.write(f"백엔드: **{b_res['label']}**")
                if b_res["state"] == "ok":
                    db_res = check_db_health(base_url, token=token)
                    st.write(f"개발팀 DB: **{db_res['dev']['label']}**")
                    st.write(f"연구팀 DB: **{db_res['research']['label']}**")


def _render_hitl_panel(
    base_url: str,
    token: str,
    run_data: dict[str, Any],
) -> None:
    """HITL 검토 대기(waiting_hitl) 시 승인·보완 요청·중단 카드를 표시한다."""
    pending = run_data.get("pending")
    if run_data.get("status") != "waiting_hitl" or not isinstance(pending, dict):
        return

    stage = pending.get("stage") or run_data.get("stage") or ""
    title = HITL_STAGE_TITLES.get(stage, f"인간 검토 대기 ({stage})")
    with st.container(border=True):
        st.subheader(title)
        st.write(pending.get("summary") or "검토할 중간 결과를 확인하고 다음 방향을 결정해 주세요.")
        comment = st.text_area(
            "연구실장 의견 (다음 단계에 반영됩니다)",
            key=f"hitl_comment_{run_data['id']}_{pending.get('request_id')}",
            placeholder="비워 두어도 됩니다. 범위(왕대·시기)나 더 따질 쟁점을 적어 주세요.",
        )
        if run_data.get("can_revise"):
            st.caption("재반론은 한 번만 요청할 수 있으며 AI 호출이 3회 늘어납니다.")
        col_ok, col_rev, col_stop = st.columns(3)
        decision_clicked: str | None = None
        if col_ok.button("승인 (다음 단계)", type="primary", use_container_width=True):
            decision_clicked = "approved"
        if run_data.get("can_revise") and col_rev.button("재반론 요청 (+3회 호출)", use_container_width=True):
            decision_clicked = "needs_revision"
        if col_stop.button("연구 중단", use_container_width=True):
            decision_clicked = "rejected"

        if decision_clicked:
            updated, err = submit_decision(
                base_url,
                token,
                run_data["id"],
                str(pending.get("request_id") or ""),
                int(run_data.get("version") or 0),
                decision_clicked,
                comment,
                st.session_state["llm_keys"],
            )
            if err or not updated:
                st.error(err or "결정을 전송하지 못했습니다.")
            else:
                st.rerun()


def _render_run_tab(
    base_url: str,
    token: str,
    chat_id: str,
    run_data: dict[str, Any] | None,
) -> None:
    """연구 질문 입력, 진행 상태 폴링, HITL 카드, 연구팀 발언 기록을 보여 준다."""
    with st.form("start_run_form", clear_on_submit=True):
        question = st.text_area(
            "새 역사 연구 질문",
            placeholder="예: 현종·숙종대 예송논쟁의 핵심 쟁점과 정치적 성격을 사료 중심으로 검토해 줘",
            height=80,
        )
        submitted = st.form_submit_button("연구 시작", type="primary")
        if submitted:
            if len(question.strip()) < 2:
                st.error("연구 질문을 2글자 이상 입력해 주세요.")
            else:
                started, err = start_run(
                    base_url,
                    token,
                    chat_id,
                    question,
                    st.session_state.get("selected_models") or None,
                    st.session_state["llm_keys"],
                )
                if err or not started:
                    st.error(err or "연구를 시작하지 못했습니다.")
                else:
                    st.session_state["selected_run_id"] = started.get("id")
                    st.rerun()

    if not run_data:
        st.caption("위 입력창에 연구 질문을 적고 '연구 시작'을 누르면 연구 계획부터 진행됩니다.")
        return

    status = run_data.get("status") or ""
    stage = run_data.get("stage") or ""
    usage = run_data.get("usage") or {}
    c1, c2, c3 = st.columns(3)
    c1.metric("현재 단계", STAGE_LABELS.get(stage, stage))
    c2.metric("진행 상태", STATUS_LABELS.get(status, status))
    c3.metric(
        "모델 호출 / 토큰",
        f"{usage.get('calls', 0)}회 ({usage.get('input_tokens', 0)}/{usage.get('output_tokens', 0)})",
    )

    if run_data.get("mock"):
        st.caption("이 연구 실행에는 모의 LLM 응답이 포함되었습니다.")
    if run_data.get("error_code"):
        st.error(f"실행 중 오류가 발생했습니다 (오류 코드: {run_data['error_code']}).")

    _render_hitl_panel(base_url, token, run_data)

    st.subheader("연구팀 협업 · 진행 기록")
    events = run_data.get("events") or []
    if not events:
        st.caption("아직 기록된 발언이나 진행 내역이 없습니다.")
    for ev in events:
        actor = ACTOR_LABELS.get(ev.get("actor", ""), ev.get("actor", ""))
        ev_stage = STAGE_LABELS.get(ev.get("stage", ""), ev.get("stage", ""))
        model_tag = f" · {ev['model']}" if ev.get("model") else ""
        header = f"#{ev.get('seq', '')} {actor} ({ev_stage}{model_tag})"
        with st.expander(header, expanded=ev.get("type") in {"agent_message", "hitl_request"}):
            st.write(ev.get("content") or "")
            if ev.get("created_at"):
                st.caption(f"시각: {to_kst(ev['created_at'])}")

    # queued 또는 running 상태일 때 2.5초 간격으로 자동 폴링해 최신 상태를 반영한다
    if status in {"queued", "running"}:
        st.info("연구팀이 작업을 진행 중입니다. 잠시 후 자동으로 화면을 갱신합니다.")
        if st.button("지금 새로고침"):
            st.rerun()
        time.sleep(POLL_INTERVAL_SECONDS)
        st.rerun()


def _render_sources_tab(run_data: dict[str, Any] | None) -> None:
    """자료 탭: 번호([P] 발췌, [S] 서지)·접근 수준·이용조건·발췌·원본 링크를 표시한다."""
    st.subheader("탐색한 자료")
    st.caption("[P]는 이용조건이 확인된 발췌를 읽은 자료, [S]는 서지만 확인한 자료입니다.")
    if not run_data or not (run_data.get("sources") or []):
        st.caption("아직 이 연구에서 수집된 자료가 없습니다.")
        return
    for src in run_data["sources"]:
        with st.container(border=True):
            title = src.get("title") or "(제목 없음)"
            st.markdown(f"**[{src.get('mark', '-')}] {title}**")
            meta_parts = [
                f"제공처: `{src.get('provider', '-')}`",
                f"저자: {src.get('authors') or '미상'}",
                f"연도: {src.get('year') or '미상'}",
                f"접근 수준: {ACCESS_LABELS.get(src.get('access_level', ''), src.get('access_level', ''))}",
            ]
            st.caption(" | ".join(meta_parts))
            if src.get("excerpt"):
                if src.get("label") or src.get("date"):
                    st.caption(" · ".join(str(x) for x in (src.get("label"), src.get("date")) if x))
                with st.expander("읽은 발췌 보기"):
                    st.text(src["excerpt"])
            if src.get("terms"):
                st.caption(f"이용조건: {src['terms']}")
            if src.get("url"):
                official = (urlsplit(src["url"]).hostname or "").endswith(".history.go.kr")
                label = "국편 누리집에서 대조 열람(국역은 제공되는 경우)" if official else "원본 페이지 열기"
                st.markdown(f"[{label}]({src['url']})")


def _render_report_tab(run_data: dict[str, Any] | None) -> None:
    """보고서 탭: 최종 서술형 보고서 본문과 인용 대조표를 표시한다."""
    st.subheader("연구 보고서 및 인용 대조")
    report = run_data.get("report") if run_data else None
    if not isinstance(report, dict):
        st.caption("HITL ③ 최종 논지 검토 승인 후 보고서가 생성됩니다.")
        return

    st.warning("초안 — 사람이 원문을 검증하기 전에는 인용할 수 없습니다.")
    st.markdown(f"### {report.get('title') or '연구 보고서'}")
    st.markdown(report.get("body") or "")
    st.divider()
    st.markdown("#### 인용 대조 목록")
    citations = report.get("citations") or []
    if not citations:
        st.caption("연결된 인용 항목이 없습니다.")
    else:
        for cite in citations:
            access_txt = ACCESS_LABELS.get(
                cite.get("access_level", ""), cite.get("access_level", "")
            )
            result = {"unverified": "사람 검증 전"}.get(cite.get("result"), cite.get("result", "-"))
            st.write(
                f"- `{cite.get('mark', '')}` · 출처 ID `{cite.get('source_id', '-')}` "
                f"· 상태: **{result}** ({access_txt})"
            )


def _render_knowledge_tab(base_url: str, token: str) -> None:
    """연구 지식 탭: 축적된 지식 열람 및 연구실장 검증(verified/rejected) 기록."""
    st.subheader("축적된 연구 지식")
    items, err = list_knowledge(base_url, token)
    if err:
        st.error(err)
        return
    if not items:
        st.caption("아직 저장된 연구 지식이 없습니다. 보고서 완료 후 지식이 축적됩니다.")
        return

    for item in items:
        item_id = item.get("id")
        with st.container(border=True):
            st.markdown(f"**{item.get('topic') or '(주제 없음)'}** (`{item.get('kind', '')}`)")
            st.write(item.get("content") or "")
            st.caption(
                f"검증 상태: {item.get('verify') or '미검증'} | "
                f"생성 시각: {to_kst(item.get('created_at'))}"
            )
            with st.form(f"verify_k_{item_id}"):
                v_col, m_col = st.columns([1, 2])
                verdict = v_col.selectbox(
                    "판정",
                    options=["verified", "rejected"],
                    format_func=lambda v: "검증 완료" if v == "verified" else "반려",
                    key=f"verdict_{item_id}",
                )
                memo = m_col.text_input(
                    "검증 메모",
                    placeholder="검증 근거 또는 반려 사유를 입력하세요",
                    key=f"memo_{item_id}",
                )
                if st.form_submit_button("검증 저장"):
                    if not memo.strip():
                        st.error("검증 메모를 입력해 주세요.")
                    else:
                        _, v_err = verify_knowledge(base_url, token, item_id, verdict, memo)
                        if v_err:
                            st.error(v_err)
                        else:
                            st.success("검증 상태를 저장했습니다.")
                            st.rerun()


def _render_dev_tab(base_url: str, token: str) -> None:
    """개발팀 기록 탭(서버 dev_view=true일 때만 표시)."""
    st.subheader("개발팀 협업 · 기록 현황")
    summary, err = fetch_dev_summary(base_url, token)
    if err or not summary:
        st.error(err or "개발팀 기록을 불러오지 못했습니다.")
        return

    c1, c2, c3 = st.columns(3)
    c1.metric("개발 대화", summary.get("conversations", 0))
    c2.metric("개발 메시지", summary.get("messages", 0))
    c3.metric("개발 기록", summary.get("records", 0))

    st.markdown("#### 최근 개발 기록")
    recent = summary.get("recent") or []
    if not recent:
        st.caption("아직 기록된 개발 이벤트가 없습니다.")
    else:
        for row in recent:
            st.write(
                f"- `{dev_time_label(row)}` "
                f"**{row.get('actor', '-')}** — {row.get('summary', '')}"
            )


def render_app() -> None:
    """Streamlit 화면 전체 진입점."""
    st.set_page_config(
        page_title="AI 역사학 연구실",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _init_session_state()

    base_url, source_label = resolve_api_base_url()
    if base_url is None:
        st.error(
            f"{source_label}에 설정된 API_BASE_URL 형식이 올바르지 않습니다. "
            "http:// 또는 https:// 로 시작하는 주소를 입력해 주세요."
        )
        return

    cfg, cfg_err = fetch_config(base_url)
    if cfg_err or cfg is None:
        st.title("AI 역사학 연구실")
        st.error(cfg_err or "백엔드 서버 설정을 불러올 수 없습니다.")
        if st.button("다시 연결 시도", type="primary"):
            st.rerun()
        return

    token = st.session_state.get("auth_token") or ""
    if not token:
        _render_auth_screen(base_url, cfg)
        return

    # 토큰이 있으면 사용자 정보와 대화 목록을 불러온다
    if st.session_state.get("user_info") is None:
        user, me_err = fetch_me(base_url, token)
        if me_err or not user:
            st.session_state["auth_token"] = ""
            st.error(me_err or "세션이 만료되었습니다. 다시 로그인해 주세요.")
            st.rerun()
            return
        st.session_state["user_info"] = user

    chats, chat_err = list_chats(base_url, token)
    if chat_err or chats is None:
        st.error(chat_err or "대화 목록을 불러오지 못했습니다.")
        chats = []

    _render_sidebar(base_url, source_label, cfg, token, chats)

    _render_mode_badge(bool(cfg.get("mock_llm")))

    chat_id = st.session_state.get("selected_chat_id")
    run_data: dict[str, Any] | None = None
    if chat_id:
        runs, runs_err = list_runs(base_url, token, chat_id)
        if runs_err:
            st.error(runs_err)
            runs = []
        if runs:
            run_ids = [r["id"] for r in runs]
            run_labels = {
                r["id"]: f"{r.get('question', '')[:36]} ({STATUS_LABELS.get(r.get('status', ''), r.get('status', ''))})"
                for r in runs
            }
            cur_run = st.session_state.get("selected_run_id")
            if cur_run not in run_ids:
                cur_run = run_ids[0]
                st.session_state["selected_run_id"] = cur_run
            chosen_run = st.selectbox(
                "연구 실행 선택",
                options=run_ids,
                index=run_ids.index(cur_run),
                format_func=lambda rid: run_labels.get(rid, rid),
            )
            st.session_state["selected_run_id"] = chosen_run
            run_data, run_err = get_run(base_url, token, chosen_run)
            if run_err:
                st.error(run_err)

    tab_names = ["연구 대화 · 진행", "자료", "보고서", "연구 지식"]
    show_dev = bool(cfg.get("dev_view"))
    if show_dev:
        tab_names.append("개발팀 기록")

    tabs = st.tabs(tab_names)
    with tabs[0]:
        if not chat_id:
            st.info("왼쪽 사이드바에서 '+ 새 연구 대화'를 만들어 연구를 시작하세요.")
        else:
            _render_run_tab(base_url, token, chat_id, run_data)
    with tabs[1]:
        _render_sources_tab(run_data)
    with tabs[2]:
        _render_report_tab(run_data)
    with tabs[3]:
        _render_knowledge_tab(base_url, token)
    if show_dev:
        with tabs[4]:
            _render_dev_tab(base_url, token)


if __name__ == "__main__":
    render_app()
