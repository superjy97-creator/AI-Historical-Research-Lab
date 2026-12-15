import json
import logging
import os
import socket
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier

import httpx
import pytest

from backend import llm


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    connect = socket.socket.connect
    getaddrinfo = socket.getaddrinfo

    def local_connect(sock, address):
        # Windows의 asyncio는 내부 깨우기용 socketpair를 루프백으로 만든다.
        if address[0] not in ("127.0.0.1", "::1"):
            raise AssertionError("외부 네트워크 접속 금지")
        return connect(sock, address)

    def local_resolve(host, *args, **kwargs):
        if host not in ("127.0.0.1", "::1"):
            raise AssertionError("외부 이름 조회 금지")
        return getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", local_connect)
    monkeypatch.setattr(socket, "getaddrinfo", local_resolve)
    monkeypatch.setattr(llm, "_ENV_PATH", tmp_path / ".env")
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    for provider in llm.PROVIDERS:
        for suffix in ("MODELS", "DEFAULT_MODEL"):
            monkeypatch.delenv(f"RESEARCH_{provider.upper()}_{suffix}", raising=False)
    for name in (
        *llm._AUTO_AUTH,
        "CREWAI_DISABLE_TELEMETRY",
        "CREWAI_TRACING_ENABLED",
        "OTEL_SDK_DISABLED",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(logging, "_logRecordFactory", logging.getLogRecordFactory())


def test_allowed_models_prioritizes_environment_and_rejects_unlisted_default(
    monkeypatch,
):
    llm._ENV_PATH.write_text(
        "RESEARCH_OPENAI_MODELS=custom-a, custom-b, custom-a, google/wrong\n"
        "RESEARCH_OPENAI_DEFAULT_MODEL=custom-b\n",
        encoding="utf-8",
    )
    assert llm.allowed_models("openai") == (["custom-a", "custom-b"], "custom-b")
    monkeypatch.setenv("RESEARCH_OPENAI_MODELS", "custom-c")
    assert llm.allowed_models("openai") == (["custom-c"], "custom-c")
    monkeypatch.setenv("RESEARCH_OPENAI_MODELS", "")
    assert llm.allowed_models("openai") == (
        list(llm.DEFAULT_MODELS["openai"]),
        "gpt-6-luna",
    )


def test_fake_and_invalid_inputs_never_load_sdk(monkeypatch):
    def unexpected(provider):
        pytest.fail("공급사 SDK 초기화가 일어났습니다")

    monkeypatch.setattr(llm, "_native_provider", unexpected)
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-demo")
    result = llm.call("openai", "gpt-6-luna", "", "지침", "질문", fake=True)
    assert result["text"].startswith("[모의 응답]")
    assert (
        result["model"],
        result["fake"],
        result["input_tokens"],
        result["output_tokens"],
    ) == (
        "gpt-6-luna",
        True,
        0,
        0,
    )
    for key in ("", "  ", "YOUR_API_KEY"):
        with pytest.raises(llm.LlmError, match="^missing_api_key$"):
            llm.call("openai", "gpt-6-luna", key, "", "")
    with pytest.raises(llm.LlmError, match="^invalid_model$"):
        llm.call("openai", "gemini-4-neon", "demo", "", "")
    with pytest.raises(llm.LlmError, match="^invalid_provider$"):
        llm.call("other", "model", "demo", "", "")
    for limit in (0, -1, 0.5, True):
        with pytest.raises(llm.LlmError, match="^invalid_output_token_limit$"):
            llm.call("openai", "gpt-6-luna", "demo", "", "", max_output_tokens=limit)


_ANSWERS = {
    "api.openai.com": {
        "id": "chatcmpl-demo",
        "object": "chat.completion",
        "created": 1,
        "model": "gpt-6-luna",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "응답"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
    },
    "api.anthropic.com": {
        "id": "msg_demo",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": "응답"}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 7, "output_tokens": 3},
    },
    "generativelanguage.googleapis.com": {
        "candidates": [
            {
                "content": {"role": "model", "parts": [{"text": "응답"}]},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 7,
            "candidatesTokenCount": 3,
            "totalTokenCount": 10,
        },
    },
}


@pytest.mark.parametrize(
    ("provider", "host", "header", "prefix", "token_field"),
    [
        (
            "openai",
            "api.openai.com",
            "authorization",
            "Bearer ",
            "max_completion_tokens",
        ),
        ("anthropic", "api.anthropic.com", "x-api-key", "", "max_tokens"),
        (
            "google",
            "generativelanguage.googleapis.com",
            "x-goog-api-key",
            "",
            "maxOutputTokens",
        ),
    ],
)
def test_native_adapter_sends_only_explicit_key(
    monkeypatch, provider, host, header, prefix, token_field
):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://elsewhere.invalid")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.invalid")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://elsewhere.invalid")
    monkeypatch.setenv("CREWAI_TRACING_ENABLED", "true")
    for name in llm._AUTO_AUTH:
        monkeypatch.setenv(name, "ambient-demo")

    sent = []

    def send(self, request, *args, **kwargs):
        sent.append(request)
        return httpx.Response(200, json=_ANSWERS[host], request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    model = llm.DEFAULT_MODELS[provider][0]
    result = llm.call(provider, model, "request-key-demo", "지침", "질문")
    assert (
        llm.call(
            provider, model, "request-key-demo", "지침", "질문", max_output_tokens=345
        )
        == result
    )
    request, custom_request = sent
    assert request.url.host == host and request.url.scheme == "https"
    assert request.headers[header] == f"{prefix}request-key-demo"
    assert not any("ambient-demo" in value for value in request.headers.values())
    for captured, expected in ((request, 2000), (custom_request, 345)):
        body = json.loads(captured.content)
        assert body.get("generationConfig", body)[token_field] == expected
    encoded = json.dumps(json.loads(request.content), ensure_ascii=False)
    assert "지침" in encoded and "질문" in encoded
    assert result == {
        "text": "응답",
        "model": model,
        "input_tokens": 7,
        "output_tokens": 3,
        "fake": False,
    }
    assert os.environ["CREWAI_DISABLE_TELEMETRY"] == "true"
    assert os.environ["CREWAI_TRACING_ENABLED"] == "false"
    assert os.environ["OTEL_SDK_DISABLED"] == "true"
    assert not any(name in os.environ for name in llm._AUTO_AUTH)


@pytest.mark.parametrize("provider", llm.PROVIDERS)
@pytest.mark.parametrize("truncated", [True, False])
def test_native_adapter_rejects_truncation_and_empty_text(
    monkeypatch, provider, truncated
):
    def send(self, request, *args, **kwargs):
        body = deepcopy(_ANSWERS[request.url.host])
        if provider == "openai":
            choice = body["choices"][0]
            if truncated:
                choice["finish_reason"] = "length"
            else:
                choice["message"]["content"] = " "
        elif provider == "anthropic":
            if truncated:
                body["stop_reason"] = "max_tokens"
            else:
                body["content"] = []
        else:
            if truncated:
                body["candidates"][0]["finishReason"] = "MAX_TOKENS"
            else:
                body["candidates"] = []
        return httpx.Response(200, json=body, request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    code = "output_truncated" if truncated else "empty_response"
    with pytest.raises(llm.LlmError, match=f"^{code}$"):
        llm.call(provider, llm.DEFAULT_MODELS[provider][0], "demo", "지침", "질문")


def test_openai_responses_also_sends_cap_and_detects_truncation(monkeypatch):
    native_provider = llm._native_provider

    def responses_provider(provider):
        adapter, retry_scope = native_provider(provider)
        monkeypatch.setattr(adapter, "_effective_api", lambda self: "responses")
        return adapter, retry_scope

    def send(self, request, *args, **kwargs):
        assert request.url.path == "/v1/responses"
        assert json.loads(request.content)["max_output_tokens"] == 123
        body = {
            "id": "resp_demo",
            "object": "response",
            "status": "incomplete",
            "incomplete_details": {"reason": "max_output_tokens"},
            "output": [],
        }
        return httpx.Response(200, json=body, request=request)

    monkeypatch.setattr(llm, "_native_provider", responses_provider)
    monkeypatch.setattr(httpx.Client, "send", send)
    with pytest.raises(llm.LlmError, match="^output_truncated$"):
        llm.call("openai", "gpt-6-luna", "demo", "지침", "질문", max_output_tokens=123)


def test_native_provider_error_is_safe_and_is_not_retried(monkeypatch, caplog, capsys):
    requests = []

    def send(self, request, *args, **kwargs):
        requests.append(request)
        body = {"error": {"message": "request-key-demo and private prompt"}}
        return httpx.Response(429, json=body, request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    with pytest.raises(llm.LlmError, match="^rate_limited$") as raised:
        llm.call("openai", "gpt-6-luna", "request-key-demo", "", "private prompt")
    assert raised.value.code == "rate_limited"
    assert raised.value.__context__ is None
    assert len(requests) == 1
    assert "request-key-demo" not in caplog.text and "private prompt" not in caplog.text
    output = capsys.readouterr()
    assert "request-key-demo" not in output.out + output.err
    assert "private prompt" not in output.out + output.err


def test_parallel_requests_keep_keys_and_usage_separate(monkeypatch):
    barrier = Barrier(2, timeout=10)

    def send(self, request, *args, **kwargs):
        barrier.wait()
        body = {**_ANSWERS["api.openai.com"]}
        key = request.headers["authorization"]
        count = 7 if key == "Bearer demo-one" else 9
        body["usage"] = {
            "prompt_tokens": count,
            "completion_tokens": 3,
            "total_tokens": count + 3,
        }
        return httpx.Response(200, json=body, request=request)

    monkeypatch.setattr(httpx.Client, "send", send)

    def invoke(key):
        return llm.call("openai", "gpt-6-luna", key, "지침", "질문")["input_tokens"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(invoke, ("demo-one", "demo-two"))) == [7, 9]


def test_native_timeout_has_its_own_code_and_is_not_retried(monkeypatch):
    requests = []

    def send(self, request, *args, **kwargs):
        requests.append(request)
        raise httpx.ReadTimeout("slow", request=request)

    monkeypatch.setattr(httpx.Client, "send", send)
    with pytest.raises(llm.LlmError, match="^llm_timeout$"):
        llm.call("openai", "gpt-6-luna", "demo", "", "질문")
    assert len(requests) == 1
