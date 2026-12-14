"""연구팀 학술 서지(metadata) 검색 어댑터.

[역할]
OpenAlex 에서 실제 논문·학술서·연구보고서의 서지정보(제목·저자·연도·게재지·DOI)만 검색한다.
본문을 읽는 자료(공식 문서·이용조건 확인 초록)는 `backend/web_text.py`가 맡는다.

[원칙과 흐름]
1. 초록·본문·스니펫은 요청하지도, 반환하지도 않는다.
2. 백과·위키류는 연구 자료로 쓰지 않는다. 유형을 논문·학술서·보고서로 제한한다.
3. 개인 이메일 없이 프로젝트 식별 User-Agent 를 쓰고, OPENALEX_API_KEY 는 Authorization 헤더로만 보낸다.
4. 제공처 호출은 예외를 격리한다. HTTP 429 는 Retry-After 가 2초 이하일 때만 1회 재시도한다.
5. 모든 문자열과 연도는 MariaDB `연구_출처` 열 길이에 맞춰 정규화한다.
"""

from __future__ import annotations

import ssl
import time
from collections.abc import Iterable
from typing import Any
from urllib.parse import urlsplit

import httpx

from backend.config import setting

PROVIDERS: tuple[str, ...] = ("openalex",)
OPENALEX_TYPES = "article|review|book|book-chapter|report"

# 개인 이메일·계정명·저장소 주소를 넣지 않는 식별 헤더(사용자 식별 정보를 외부 요청에 싣지 않는다)
USER_AGENT = "AIHistoricalResearchLab/0.1 (educational project)"
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json",
}
DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
MAX_RETRY_AFTER_SECONDS = 2.0
MAX_LIMIT = 20

# db/110_ahrl_research.sql `연구_출처` 열 길이에 맞춘 상한
MAX_LEN_PROVIDER = 40
MAX_LEN_EXTERNAL_ID = 200
MAX_LEN_URL = 1000
MAX_LEN_TITLE = 500
MAX_LEN_AUTHORS = 300
MAX_LEN_LANGUAGE = 20
MAX_LEN_SOURCE_TYPE = 40


def _clip(value: Any, max_len: int) -> str | None:
    """문자열 앞뒤 공백을 정리하고 DB 열 길이에 맞춰 자른다."""
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split()).strip()
    if not cleaned:
        return None
    return cleaned[:max_len]


def _clean_url(value: Any) -> str | None:
    """http/https 주소만 허용하고 DB 열 길이(1000자) 안으로 정리한다."""
    text = _clip(value, MAX_LEN_URL)
    if not text:
        return None
    parsed = urlsplit(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return text


def _clean_year(value: Any) -> int | None:
    """발행연도를 MariaDB SMALLINT 안전 범위 정수로 변환한다."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    if -5000 <= year <= 9999:
        return year
    return None


def _build_item(
    *,
    provider: str,
    external_id: Any,
    url: Any,
    title: Any,
    authors: Any,
    year: Any,
    language: Any,
    source_type: Any,
) -> dict[str, Any] | None:
    """제공처별 원시 응답을 계약 §3 공통 서지 사전으로 정규화한다."""
    prov = _clip(provider, MAX_LEN_PROVIDER)
    ext_id = _clip(external_id, MAX_LEN_EXTERNAL_ID)
    clean_title = _clip(title, MAX_LEN_TITLE)
    clean_type = _clip(source_type, MAX_LEN_SOURCE_TYPE) or "reference"
    if not prov or not ext_id or not clean_title:
        return None
    return {
        "provider": prov,
        "external_id": ext_id,
        "url": _clean_url(url),
        "title": clean_title,
        "authors": _clip(authors, MAX_LEN_AUTHORS),
        "year": _clean_year(year),
        "language": _clip(language, MAX_LEN_LANGUAGE),
        "source_type": clean_type,
    }


def _parse_retry_after(header_value: str | None) -> float | None:
    """Retry-After 헤더의 초 단위 숫자를 해석한다(날짜 형식 등은 긴 대기로 간주해 None)."""
    if not header_value:
        return None
    try:
        seconds = float(header_value.strip())
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def _get_json(
    client: httpx.Client,
    url: str,
    params: dict[str, Any],
    *,
    extra_headers: dict[str, str] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """GET 요청을 보내고 JSON 사전을 돌려준다. 429는 짧은 Retry-After만 1회 재시도한다."""
    headers = {**DEFAULT_HEADERS, **(extra_headers or {})}
    for attempt in range(2):
        try:
            response = client.get(url, params=params, headers=headers)
        except httpx.TimeoutException:
            return None, "timeout"
        except httpx.RequestError:
            return None, "network_error"

        if response.status_code == 429:
            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            if (
                attempt == 0
                and retry_after is not None
                and retry_after <= MAX_RETRY_AFTER_SECONDS
            ):
                if retry_after > 0:
                    time.sleep(retry_after)
                continue
            return None, "rate_limited"

        if response.status_code != 200:
            return None, f"http_{response.status_code}"

        try:
            data = response.json()
        except ValueError:
            return None, "invalid_json"

        if not isinstance(data, dict):
            return None, "invalid_json"
        return data, None

    return None, "rate_limited"


def openalex_item(work: dict[str, Any]) -> dict[str, Any] | None:
    """OpenAlex 논문 한 건을 공통 서지 사전으로 바꾼다. 게재지·DOI 는 참고문헌용이다."""
    author_names: list[str] = []
    for authorship in (work.get("authorships") or [])[:5]:
        if not isinstance(authorship, dict):
            continue
        author = authorship.get("author")
        if isinstance(author, dict) and author.get("display_name"):
            author_names.append(str(author["display_name"]))
    primary = work.get("primary_location")
    primary = primary if isinstance(primary, dict) else {}
    venue = primary.get("source")
    doi = work.get("doi")
    item = _build_item(
        provider="openalex",
        external_id=doi or work.get("id"),
        url=primary.get("landing_page_url") or doi or work.get("id"),
        title=work.get("display_name"),
        authors=", ".join(author_names) if author_names else None,
        year=work.get("publication_year"),
        language=work.get("language"),
        source_type=work.get("type") or "academic_work",
    )
    if item:
        item["venue"] = _clip(venue.get("display_name"), MAX_LEN_TITLE) if isinstance(venue, dict) else None
        item["doi"] = _clean_url(doi)
    return item


def _search_openalex(
    client: httpx.Client, query: str, limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    """OpenAlex 학술 서지 검색(select 로 초록 제외, 키는 공식 Bearer 헤더로만 전달)."""
    params = {
        "search": query,
        "filter": f"is_retracted:false,type:{OPENALEX_TYPES}",
        "per-page": limit,
        "select": "id,doi,display_name,publication_year,authorships,language,type,primary_location,is_retracted",
    }
    api_key = setting("OPENALEX_API_KEY")
    extra_headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
    data, error = _get_json(client, "https://api.openalex.org/works", params, extra_headers=extra_headers)
    if error or data is None:
        return [], error
    works = [w for w in data.get("results") or [] if isinstance(w, dict) and not w.get("is_retracted")]
    return [item for item in map(openalex_item, works) if item], None


_ADAPTERS = {"openalex": _search_openalex}


def search(
    query: str,
    providers: Iterable[str] = PROVIDERS,
    limit: int = 5,
    *,
    client: httpx.Client | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """지정한 제공처들에서 공개 서지정보만 검색해 (자료 목록, 시도 기록)을 돌려준다.

    [실패 격리] 제공처 하나가 타임아웃·429·네트워크 오류로 실패해도 나머지 제공처를 계속 조회한다.
    """
    cleaned_query = " ".join((query or "").split()).strip()
    if not cleaned_query or limit <= 0:
        return [], []
    per_provider_limit = min(int(limit), MAX_LIMIT)

    all_items: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    owns_client = client is None
    active_client = (
        httpx.Client(verify=ssl.create_default_context(), timeout=DEFAULT_TIMEOUT, follow_redirects=False)
        if owns_client
        else client
    )
    try:
        for provider in providers:
            adapter = _ADAPTERS.get(provider)
            if adapter is None:
                attempts.append(
                    {
                        "provider": str(provider),
                        "ok": False,
                        "count": 0,
                        "error": "unsupported_provider",
                    }
                )
                continue

            try:
                found, error = adapter(active_client, cleaned_query, per_provider_limit)
            except Exception:  # noqa: BLE001 - 제공처 1곳 오류가 전체 검색을 막지 않게 격리
                attempts.append(
                    {
                        "provider": provider,
                        "ok": False,
                        "count": 0,
                        "error": "unexpected_error",
                    }
                )
                continue

            if error is not None:
                attempts.append(
                    {"provider": provider, "ok": False, "count": 0, "error": error}
                )
                continue

            added = 0
            for item in found:
                key = (item["provider"], item["external_id"])
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                all_items.append(item)
                added += 1
            attempts.append(
                {"provider": provider, "ok": True, "count": added, "error": None}
            )
    finally:
        if owns_client:
            active_client.close()

    return all_items, attempts
