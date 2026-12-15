"""시연 서버의 공급사별 CrewAI 호출과 모의 응답."""

import logging
import os
import re
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from threading import Lock

import dotenv
from dotenv.main import _load_dotenv_disabled

PROVIDERS = ("anthropic", "openai", "google")
DEFAULT_MODELS = {
    "anthropic": ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"),
    "openai": ("gpt-6-luna", "gpt-6.2-sol", "gpt-6.3-astra"),
    "google": ("gemini-3.5-flash-lite", "gemini-4-neon", "gemini-4-hydrogen"),
}
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"
_AUTO_AUTH = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "OPENAI_API_KEY",
    "OPENAI_ADMIN_KEY",
    "OPENAI_CUSTOM_HEADERS",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
)
# 반론·초안처럼 긴 답은 45초를 넘긴다(12/15 배포 실행에서 2차 연구 실패). 호출은 배경 작업이라 화면을 붙잡지 않는다
_TIMEOUT = 240
_DEFAULT_MAX_OUTPUT_TOKENS = 2000
_OUTPUT_TOKEN_PARAMETER = {
    "anthropic": "max_tokens",
    "openai": "max_completion_tokens",
    "google": "max_output_tokens",
}
_runtime_lock = Lock()
_inside_llm_call = ContextVar("inside_llm_call", default=False)
_finish_reason = ContextVar("llm_finish_reason", default=None)


class _QuietEvents:
    # CrewAI 콘솔 이벤트에 프롬프트·응답·오류 원문이 실리지 않게 한다.
    def _ignore_event(self, *args, **kwargs):
        return None

    _emit_call_started_event = _ignore_event
    _emit_call_failed_event = _ignore_event

    def _emit_call_completed_event(self, *args, finish_reason=None, **kwargs):
        # CrewAI는 종료 사유를 이 훅에 전달하지만 call()은 텍스트만 반환한다.
        _finish_reason.set(finish_reason)


class LlmError(RuntimeError):
    """API와 이벤트에 보낼 고정 오류 코드."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def allowed_models(provider: str) -> tuple[list[str], str]:
    if provider not in PROVIDERS:
        raise LlmError("invalid_provider")
    prefix = f"RESEARCH_{provider.upper()}"
    names = (f"{prefix}_MODELS", f"{prefix}_DEFAULT_MODEL")
    # dotenv를 프로세스 환경으로 올리지 않는다. 모델 두 항목만 사용한다.
    file_values = {}
    if not all(name in os.environ for name in names) and not _load_dotenv_disabled():
        file_values = dotenv.dotenv_values(
            _ENV_PATH, encoding="utf-8", interpolate=False
        )
    raw_models, raw_default = (
        os.environ.get(name, file_values.get(name)) for name in names
    )
    configured = dict.fromkeys(part.strip() for part in (raw_models or "").split(","))
    models = [model for model in configured if _MODEL_ID.fullmatch(model)] or list(
        DEFAULT_MODELS[provider]
    )
    default = (raw_default or "").strip()
    return models, default if default in models else models[0]


@lru_cache(maxsize=1)
def _load_native_providers():
    # CrewAI 1.15.50은 import 중 load_dotenv()를 호출한다. 현재 작업에서만
    # 그 호출을 막아 API와 DB의 다른 요청은 파일 설정을 계속 읽게 한다.
    original_loader = dotenv.load_dotenv

    def guarded_loader(*args, **kwargs):
        if _inside_llm_call.get():
            return False
        return original_loader(*args, **kwargs)

    dotenv.load_dotenv = guarded_loader
    try:
        from crewai.llms.providers.anthropic.completion import AnthropicCompletion
        from crewai.llms.providers.gemini.completion import GeminiCompletion
        from crewai.llms.providers.openai.completion import OpenAICompletion
        from crewai.llms.retry import _active_llm_rate_limit_retry
    finally:
        dotenv.load_dotenv = original_loader

    class QuietAnthropic(_QuietEvents, AnthropicCompletion):
        pass

    class QuietOpenAI(_QuietEvents, OpenAICompletion):
        @staticmethod
        def _extract_responses_finish_reason_and_id(response):
            reason, response_id = (
                OpenAICompletion._extract_responses_finish_reason_and_id(response)
            )
            # 일부 모델은 Chat Completions 대신 Responses API로 전환된다.
            if reason == "incomplete":
                reason = getattr(response.incomplete_details, "reason", None) or reason
            return reason, response_id

    class QuietGemini(_QuietEvents, GeminiCompletion):
        pass

    adapters = {
        "anthropic": QuietAnthropic,
        "openai": QuietOpenAI,
        "google": QuietGemini,
    }
    return adapters, _active_llm_rate_limit_retry


def _protected_log_factory(factory):
    def create_record(*args, **kwargs):
        record = factory(*args, **kwargs)
        if _inside_llm_call.get():
            # CrewAI는 호출 오류를 다시 던지기 전에 SDK 원문을 로깅한다.
            record.msg = "LLM 라이브러리 로그의 상세 내용을 가렸습니다."
            record.args = ()
            record.exc_info = record.exc_text = record.stack_info = None
        return record

    create_record.ahrl_llm_protected = True
    return create_record


def _native_provider(provider: str):
    with _runtime_lock:
        for name in _AUTO_AUTH:
            os.environ.pop(name, None)
        os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"
        os.environ["CREWAI_TRACING_ENABLED"] = "false"
        os.environ["OTEL_SDK_DISABLED"] = "true"
        factory = logging.getLogRecordFactory()
        if not getattr(factory, "ahrl_llm_protected", False):
            logging.setLogRecordFactory(_protected_log_factory(factory))
        adapters, retry_scope = _load_native_providers()
        return adapters[provider], retry_scope


def _client_options(provider: str) -> dict:
    # 설정된 대체 주소나 Vertex 자격 증명으로 사용자 키를 보내지 않는다.
    if provider == "google":
        return {
            "use_vertexai": False,
            "client_params": {
                "http_options": {
                    "base_url": "https://generativelanguage.googleapis.com",
                    "timeout": _TIMEOUT * 1000,
                    "retry_options": {"attempts": 1},
                    "client_args": {"follow_redirects": False},
                }
            },
        }
    return {
        "base_url": "https://api.openai.com/v1"
        if provider == "openai"
        else "https://api.anthropic.com",
        "max_retries": 0,
    }


def call(
    provider: str,
    model: str,
    api_key: str,
    system: str,
    prompt: str,
    *,
    fake: bool = False,
    max_output_tokens: int = _DEFAULT_MAX_OUTPUT_TOKENS,
) -> dict:
    if model not in allowed_models(provider)[0]:
        raise LlmError("invalid_model")
    if type(max_output_tokens) is not int or max_output_tokens < 1:
        raise LlmError("invalid_output_token_limit")
    if fake:
        return {
            "text": "[모의 응답] 이 단계의 연구 결과를 시연하기 위한 예시입니다.",
            "model": model,
            "input_tokens": 0,
            "output_tokens": 0,
            "fake": True,
        }
    key = (api_key or "").strip()
    if not key or key.upper() == "YOUR_API_KEY":
        raise LlmError("missing_api_key")

    guard = _inside_llm_call.set(True)
    finish_guard = _finish_reason.set(None)
    try:
        adapter, retry_scope = _native_provider(provider)
        options = _client_options(provider)
        options[_OUTPUT_TOKEN_PARAMETER[provider]] = max_output_tokens
        llm = adapter(model=model, api_key=key, timeout=_TIMEOUT, **options)
        # CrewAI 1.15.50의 429 재시도는 SDK 설정과 따로 동작한다.
        retry_token = retry_scope.set(True)
        try:
            text = llm.call(
                [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ]
            )
        finally:
            retry_scope.reset(retry_token)
        usage = llm.get_token_usage_summary()
    except ImportError:
        code = "llm_unavailable"
    except Exception as error:  # noqa: BLE001 - SDK별 원문 대신 고정 오류 코드만 전달한다.
        chain, pending = [], [error]  # 여러 겹으로 감싼 예외를 cause·context 양쪽으로 확인한다
        while pending:
            link = pending.pop(0)
            if link is not None and all(link is not seen for seen in chain):
                chain.append(link)
                pending += [link.__cause__, link.__context__]
        status = next(
            (
                v
                for e in chain
                if isinstance(v := getattr(e, "status_code", getattr(e, "code", None)), int) and 100 <= v <= 599
            ),
            None,
        )
        # 원문은 남기지 않고, 원인을 가를 수 있게 시간 초과와 상태 번호만 코드에 담는다
        if any("timeout" in type(e).__name__.lower() for e in chain):
            code = "llm_timeout"
        elif isinstance(status, int):
            code = {
                401: "invalid_api_key",
                403: "access_denied",
                404: "model_unavailable",
                429: "rate_limited",
            }.get(status, f"provider_error_{status}")
        else:
            code = "llm_call_failed"
    else:
        if _finish_reason.get() in {
            "length",
            "max_tokens",
            "max_output_tokens",
            "MAX_TOKENS",
        }:
            raise LlmError("output_truncated")
        if not isinstance(text, str) or not text.strip():
            raise LlmError("empty_response")
        if key in text:
            raise LlmError("unsafe_response")
        return {
            "text": text,
            "model": model,
            "input_tokens": usage.prompt_tokens,
            "output_tokens": usage.completion_tokens,
            "fake": False,
        }
    finally:
        _finish_reason.reset(finish_guard)
        _inside_llm_call.reset(guard)
    # except 바깥에서 고정 코드만 던져 원문 예외를 연결하지 않는다.
    raise LlmError(code)
