"""backend/sources.py 단위 시험(외부 네트워크 없이 모의 전송으로 검증)."""

from __future__ import annotations

from unittest.mock import patch

import httpx

from backend import sources


def _make_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_OpenAlex_한_곳만_쓰고_논문_유형과_게재지_DOI를_담는다():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"results": [{
            "id": "https://openalex.org/W123", "doi": "https://doi.org/10.1000/test1",
            "display_name": "예송논쟁 연구 " + ("가" * 600), "publication_year": 2020,
            "authorships": [{"author": {"display_name": "홍길동"}}], "language": "ko", "type": "article",
            "primary_location": {"landing_page_url": "https://example.org/work/1",
                                 "source": {"display_name": "역사학보"}},
        }]})

    with patch.object(sources, "setting", return_value=""), _make_client(handler) as client:
        items, attempts = sources.search("예송논쟁", limit=3, client=client)

    assert sources.PROVIDERS == ("openalex",)
    assert [a["provider"] for a in attempts] == ["openalex"] and attempts[0]["ok"]
    assert [r.url.host for r in seen] == ["api.openalex.org"]
    assert seen[0].url.params["filter"] == f"is_retracted:false,type:{sources.OPENALEX_TYPES}"
    assert "abstract" not in str(seen[0].url) and "mailto" not in str(seen[0].url).lower()
    assert "@" not in seen[0].headers["user-agent"] and "authorization" not in seen[0].headers
    assert items[0]["venue"] == "역사학보" and items[0]["doi"] == "https://doi.org/10.1000/test1"
    assert len(items[0]["title"]) <= sources.MAX_LEN_TITLE


def test_제공처_실패와_긴_429_대기는_결과_없이_기록된다():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "120"})

    with _make_client(handler) as client:
        items, attempts = sources.search("Joseon", limit=2, client=client)

    assert items == []
    assert attempts == [{"provider": "openalex", "ok": False, "count": 0, "error": "rate_limited"}]


def test_짧은_Retry_After_429는_1회_재시도한다():
    calls = {"openalex": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["openalex"] += 1
        if calls["openalex"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "https://openalex.org/W999",
                        "display_name": "Retried Work",
                        "publication_year": 2024,
                    }
                ]
            },
        )

    with _make_client(handler) as client:
        items, attempts = sources.search(
            "history", providers=("openalex",), limit=2, client=client
        )

    assert calls["openalex"] == 2
    assert attempts[0]["ok"] is True
    assert len(items) == 1
    assert items[0]["title"] == "Retried Work"


def test_빈_질의와_제외한_제공처와_중복_제거():
    assert sources.search("   ") == ([], [])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [
            {"id": "https://openalex.org/W1", "display_name": "첫번째"},
            {"id": "https://openalex.org/W1", "display_name": "중복"},
        ]})

    with _make_client(handler) as client:
        items, attempts = sources.search(
            "조선", providers=("wikipedia", "wikidata", "crossref", "openalex"), limit=5, client=client
        )

    assert [a["error"] for a in attempts[:3]] == ["unsupported_provider"] * 3
    assert attempts[3]["count"] == 1 and len(items) == 1


def test_OpenAlex_키는_헤더로만_보내고_URL과_오류에_노출하지_않는다():
    fake_api_val = "oa-test-value-12345"
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"], seen["url"] = request.headers.get("authorization", ""), str(request.url)
        return httpx.Response(200, json={"results": [{"id": "https://openalex.org/W1", "display_name": "Work 1"}]})

    with patch.object(sources, "setting", return_value=fake_api_val), _make_client(handler) as client:
        items, attempts = sources.search("Joseon", limit=2, client=client)

    assert seen["auth"] == f"Bearer {fake_api_val}" and fake_api_val not in seen["url"]
    assert fake_api_val not in str(items) + str(attempts)

    def fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed with {fake_api_val}")

    with patch.object(sources, "setting", return_value=fake_api_val), _make_client(fail_handler) as client:
        _, fail_attempts = sources.search("Joseon", limit=2, client=client)

    assert fail_attempts == [{"provider": "openalex", "ok": False, "count": 0, "error": "network_error"}]
