"""본문을 읽을 수 있는 자료 수집 어댑터(영·미 정부 공식 문서 + 개방 라이선스 학술 원문).

[역할]
`backend/sources.py`와 같은 서지 구조에 `access_level`, `terms`, `text`, `label`과 검증 정보를 붙인다.
- GOV.UK(OGL v3.0), 미국 연방관보: 기관 본문 → `fulltext`
- 학술 원문: OpenAlex 는 **탐색에만** 쓰고, 본문은 Europe PMC(JATS)·Zenodo(출판본 PDF)에서 직접 받는다.
  본문이 없고 초록만 있으면 `abstract`. 색인(OpenAlex)의 초록은 근거로 쓰지 않는다.

[보안·이용조건 원칙]
1. 고정 허용 도메인의 HTTPS 만 접속하고, 문서 주소는 검증한 식별자(PMCID·레코드 번호)로 서버가 조립한다.
2. 리다이렉트 금지, 인증서 검증 유지, 내려받는 크기와 PDF 쪽수 상한. XML 해석기를 쓰지 않는다(외부 참조 차단).
3. 개인 연락처 헤더 금지. OpenAlex 키는 `api.openalex.org`의 Authorization 헤더로만 보낸다.
4. 파일 안의 권리 선언이 CC BY·CC0 가 아니면 본문을 저장하지 않는다. 철회 문서는 쓰지 않는다.
"""

from __future__ import annotations

import io
import re
import ssl
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx
import pdfplumber

from backend.config import setting
from backend.sources import (
    DEFAULT_HEADERS,
    MAX_LIMIT,
    OPENALEX_TYPES,
    _build_item,
    _get_json,
    openalex_item,
)

ALLOWED_HOSTS: frozenset[str] = frozenset(
    {"api.openalex.org", "www.gov.uk", "www.federalregister.gov", "www.ebi.ac.uk", "zenodo.org"}
)
MAX_FILE_BYTES = 5_000_000  # 배포 서버 메모리를 고려한 상한
MAX_PDF_PAGES = 20
# Europe PMC 는 응답에 12~26초가 걸린 실측이 있어 읽기 제한을 넉넉히 둔다
DEFAULT_TIMEOUT = httpx.Timeout(connect=5.0, read=40.0, write=5.0, pool=5.0)
MAX_TEXT_LEN = 1500
MAX_PAGE_CHARS = 2_000_000
# 제3자 권리·별도 이용조건 표시가 있으면 본문을 읽은 근거로 올리지 않는다(Crown copyright 는 OGL 대상)
_RIGHTS_RE = re.compile(
    r"all rights reserved|third[- ]party (?:copyright|material|content)|©(?!\s*crown)|(?<!crown )copyright|"
    r"not (?:covered by|available under) the open government licen[cs]e|"
    r"rel\s*=\s*[\"']?license|creativecommons\.org/(?:licenses|publicdomain)|creative commons",
    re.IGNORECASE,
)
_INCORPORATED_RE = re.compile(r"incorporat(?:ed|ion) by reference", re.IGNORECASE)
RESTRICTED_TERMS = "제3자 권리·편입문서 표시가 있어 본문을 저장하지 않음(서지만 확인)"
# 파일 안의 권리 선언. 비영리·변경금지 조건이 섞이면 쓰지 않는다
_OPEN_RE = re.compile(
    r"creativecommons\.org/(?:licenses/by/\d|publicdomain/zero)|"
    r"creative commons attribution(?: \d\.\d)?(?: international)?(?: \(cc[ -]by[^)]*\))? licen[cs]e",
    re.IGNORECASE,
)
_CLOSED_RE = re.compile(r"non-?commercial|no-?deriv|share-?alike|by-nc|by-nd|by-sa|by[ ]sa", re.IGNORECASE)
_THIRD_PARTY_RE = re.compile(r"all rights reserved|reproduced (?:with|by) permission|reprinted with permission",
                             re.IGNORECASE)
_DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"()<>]+")
_ZENODO_RE = re.compile(r"(?:zenodo\.org/records?/|10\.5281/zenodo\.)(\d+)")
OGL_TERMS = (
    "Contains public sector information licensed under the Open Government Licence v3.0. "
    "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/ "
    "(본문 글만 발췌, 공백 정리, 길이 제한. 제3자 저작물·첨부는 제외 대상)"
)
FR_TERMS = (
    "미국 연방관보 발행 문서(미 연방정부 저작물). 웹 본문은 비공식 판본이므로 문구·효력은 공식 PDF와 대조해야 함 "
    "(발췌, 공백 정리, 길이 제한)"
)


def _clean_text(value: Any, max_len: int = MAX_TEXT_LEN) -> str | None:
    """본문·초록의 공백과 줄바꿈을 정리하고 상한 길이로 자른다."""
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split()).strip()
    return cleaned[:max_len] if cleaned else None


class _TextOnly(HTMLParser):
    """HTML 에서 글자만 모은다(스크립트·스타일·그림 설명 제외)."""

    SKIP = frozenset({"script", "style", "figure", "head"})

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.depth += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def _html_text(markup: str) -> str:
    parser = _TextOnly()
    parser.feed(markup[:MAX_PAGE_CHARS])
    parser.close()
    return " ".join(" ".join(parser.parts).split())


def _allowed(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme == "https" and parsed.hostname in ALLOWED_HOSTS and parsed.port is None
    except ValueError:
        return False


def _safe_get_json(client, url, params, *, extra_headers=None) -> tuple[dict[str, Any] | None, str | None]:
    """허용 도메인인지 확인한 뒤 sources._get_json 을 호출한다."""
    if not _allowed(url):
        return None, "blocked_host"
    return _get_json(client, url, params, extra_headers=extra_headers)


def _safe_get_html(client: httpx.Client, url: str) -> tuple[str | None, str | None]:
    if not _allowed(url):
        return None, "blocked_host"
    try:
        response = client.get(url, headers={**DEFAULT_HEADERS, "Accept": "text/html"})
    except httpx.TimeoutException:
        return None, "timeout"
    except httpx.RequestError:
        return None, "network_error"
    if response.status_code != 200:
        return None, f"http_{response.status_code}"
    return response.text, None


def _restricted(markup: str, incorporated: bool = False) -> bool:
    """속성(라이선스 링크)까지 보려고 원래 HTML 과 본문 글을 함께 검사한다. 다 볼 수 없으면 제한으로 본다."""
    if len(markup) > MAX_PAGE_CHARS:
        return True
    views = (markup, _html_text(markup))
    patterns = (_RIGHTS_RE, _INCORPORATED_RE) if incorporated else (_RIGHTS_RE,)
    return any(pattern.search(view) for pattern in patterns for view in views)


def _document(*, provider, external_id, url, title, authors, date, label, terms, text, restricted=False,
              **cite) -> dict | None:
    item = _build_item(
        provider=provider, external_id=external_id, url=url, title=title, authors=authors,
        year=date[:4] if date else None, language="en", source_type="공식문서",
    )
    if item is None or not text:
        return None
    if restricted:
        item.update(access_level="metadata", terms=RESTRICTED_TERMS, date=date, **cite)
    else:
        item.update(access_level="fulltext", terms=terms, text=text, label=label, date=date, **cite)
    return item


def _change_note(history: Any) -> str:
    """GOV.UK 문서의 가장 최근 변경 기록. 첫 게시 하나뿐이면 정정 없음으로 본다."""
    if not isinstance(history, list) or len(history) < 2:
        return "게시 뒤 변경 기록 없음"
    last = max((h for h in history if isinstance(h, dict)), key=lambda h: str(h.get("public_timestamp")), default={})
    return f"변경 {str(last.get('public_timestamp'))[:10]}: {_clean_text(last.get('note'), 150) or '내용 미상'}"


_STOPWORDS = frozenset({"of", "in", "on", "the", "and", "to", "for", "an", "at", "by"})


def _relevant(text: str, query: str) -> bool:
    """검색어 낱말이 두 개 이상(낱말이 하나면 하나) 온전한 낱말로 있어야 관련 문서로 본다."""
    words = {w for w in re.findall(r"[0-9a-z가-힣]{2,}", query.lower()) if w not in _STOPWORDS}

    def has(word: str) -> bool:
        if re.fullmatch(r"[a-z]{2}", word):  # US·UK 같은 약어는 대문자 낱말만 인정한다(대명사 us 제외)
            return bool(re.search(rf"\b{word.upper()}\b", text))
        if re.search("[가-힣]", word):  # 한글은 조사가 붙으므로 뒤 경계를 두지 않는다
            return word in text
        return bool(re.search(rf"\b{word}(?:s|n|ian|ians)?\b", text, re.IGNORECASE))

    # 비교할 낱말이 하나도 없으면 근거로 올리지 않는다
    return bool(words) and sum(map(has, words)) >= min(2, len(words))


def _fetch_govuk(client: httpx.Client, query: str, limit: int) -> tuple[list[dict[str, Any]], str | None]:
    """GOV.UK 검색 후 Content API 로 기관 본문을 읽는다. 검색 요약은 근거로 쓰지 않는다."""
    data, error = _safe_get_json(
        client, "https://www.gov.uk/api/search.json",
        {"q": query, "count": limit * 2, "fields": "title,link"},
    )
    if error or data is None:
        return [], error
    items: list[dict[str, Any]] = []
    failure = None  # 본문 요청 실패는 '관련 문서 0건'과 구별해 남긴다
    for found in data.get("results") or []:
        link = found.get("link") if isinstance(found, dict) else None
        if not isinstance(link, str) or not link.startswith("/") or link.startswith("//"):
            continue
        page, page_error = _safe_get_json(client, f"https://www.gov.uk/api/content{link}", {})
        if page_error or page is None:
            failure = f"body_{page_error}"
            continue
        if page.get("withdrawn_notice"):
            continue
        body = (page.get("details") or {}).get("body")
        if isinstance(body, list):
            body = next((b.get("content") for b in body if isinstance(b, dict)
                         and b.get("content_type") == "text/html"), None)
        organisations = (page.get("links") or {}).get("organisations") or []
        if isinstance(body, str) and not _relevant(f"{page.get('title')} {_html_text(body)[:MAX_TEXT_LEN]}", query):
            continue
        updated = str(page.get("public_updated_at") or page.get("first_published_at") or "")[:10]
        item = _document(
            provider="govuk", external_id=link, url=f"https://www.gov.uk{link}", title=page.get("title"),
            authors=", ".join(o["title"] for o in organisations[:3] if isinstance(o, dict) and o.get("title")) or None,
            date=updated, label="영국 정부 문서", terms=OGL_TERMS,
            text=_clean_text(_html_text(body)) if isinstance(body, str) else None,
            venue="GOV.UK", party="영국 정부의 입장·조치", locator="본문 앞부분",
            checks=_change_note((page.get("details") or {}).get("change_history")), restricted=isinstance(body, str) and _restricted(body),
        )
        if item:
            items.append(item)
        if len(items) >= limit:
            break
    return items, failure


def _fetch_federal_register(
    client: httpx.Client, query: str, limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    """연방관보 발행 문서를 찾아 본문을 읽는다. 검색 응답의 요약은 본문 근거로 쓰지 않는다."""
    data, error = _safe_get_json(
        client, "https://www.federalregister.gov/api/v1/documents.json",
        {
            "conditions[term]": query, "per_page": limit, "order": "relevance",
            "fields[]": ["document_number", "title", "type", "publication_date", "agencies", "citation",
                         "html_url", "body_html_url", "pdf_url", "correction_of", "corrections"],
        },
    )
    if error or data is None:
        return [], error
    items: list[dict[str, Any]] = []
    failure = None
    for found in (data.get("results") or [])[:limit]:
        if not isinstance(found, dict):
            continue
        markup, page_error = _safe_get_html(client, found.get("body_html_url"))
        if page_error or not markup:
            failure = f"body_{page_error}"
            continue
        text = _html_text(markup)
        start = text.find("SUMMARY:")  # 머리말을 건너뛰고 요지부터 읽는다
        if not _relevant(f"{found.get('title')} {text[max(start, 0):][:MAX_TEXT_LEN]}", query):
            continue
        agencies = found.get("agencies") or []
        item = _document(
            provider="federal_register", external_id=found.get("document_number"), url=found.get("html_url"),
            title=found.get("title"),
            authors=", ".join(a["name"] for a in agencies[:3] if isinstance(a, dict) and a.get("name")) or None,
            date=str(found.get("publication_date") or "")[:10], label="미국 연방관보(공식 PDF 미대조)", terms=FR_TERMS,
            text=_clean_text(text[max(start, 0):]),
            venue=f"Federal Register ({found.get('type') or '문서'})",
            citation=found.get("citation"), pdf=found.get("pdf_url"),
            party="미국 정부의 조치", locator="SUMMARY 이하 앞부분",
            checks=("정정 문서가 있거나 이 문서가 정정본임(원문 확인 필요)"
                    if found.get("corrections") or found.get("correction_of") else "검색 응답상 정정 표시 없음"),
            restricted=_restricted(markup, incorporated=True),
        )
        if item:
            items.append(item)
    return items, failure


def _download(client: httpx.Client, url: str) -> tuple[bytes | None, str | None]:
    """허용 도메인에서 상한 크기까지만 받는다. 리다이렉트는 따르지 않는다."""
    if not _allowed(url):
        return None, "blocked_host"
    try:
        with client.stream("GET", url, headers={**DEFAULT_HEADERS, "Accept": "*/*"}) as response:
            if response.status_code != 200:
                return None, f"http_{response.status_code}"
            data = bytearray()
            for chunk in response.iter_bytes():
                data += chunk
                if len(data) > MAX_FILE_BYTES:
                    return None, "too_large"
    except httpx.TimeoutException:
        return None, "timeout"
    except httpx.RequestError:
        return None, "network_error"
    return bytes(data), None


class _Jats(HTMLParser):
    """JATS 문서에서 논문 수준(article-meta)의 식별자·권리와 본문·초록 문단을 모은다(XML 외부 참조 미해석)."""

    NOT_OWN_TEXT = frozenset({"fig", "table-wrap", "boxed-text", "disp-quote", "ref-list"})

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.ids: dict[str, str] = {}
        self.id_type = ""
        self.rights: list[str] = []
        self.body: list[str] = []
        self.abstract: list[str] = []
        self.current: list[str] | None = None

    def _article_rights(self) -> bool:
        """그림·표 같은 하위 요소가 아니라 article-meta 바로 아래 permissions 안인가."""
        return any(a == "article-meta" and b == "permissions" for a, b in zip(self.stack, self.stack[1:], strict=False))

    def _attached(self) -> bool:
        """심사평·답글 같은 딸린 글 안인가. 그 안의 식별자·권리·문단은 주 논문의 것이 아니다."""
        return "sub-article" in self.stack or "response" in self.stack

    def handle_starttag(self, tag, attrs):
        self.stack.append(tag)
        if self._attached():
            return
        if tag == "article-id" and "article-meta" in self.stack:
            self.id_type = dict(attrs).get("pub-id-type") or ""
        if self._article_rights():
            self.rights += [value for _, value in attrs if value]
        if tag == "p" and self.current is None and not self.NOT_OWN_TEXT & set(self.stack):
            if "body" in self.stack:
                self.current = self.body
            elif "abstract" in self.stack and "article-meta" in self.stack:
                self.current = self.abstract
            if self.current is not None:
                self.current.append("")

    def handle_endtag(self, tag):
        if tag in self.stack:
            del self.stack[len(self.stack) - 1 - self.stack[::-1].index(tag):]
        if tag == "p":
            self.current = None
        if tag == "article-id":
            self.id_type = ""

    def handle_data(self, data):
        if self._attached():
            return
        if self.id_type:
            self.ids[self.id_type] = self.ids.get(self.id_type, "") + data.strip().lower()
        elif self._article_rights():
            self.rights.append(data)
        elif self.current is not None:
            self.current[-1] += data


def _same_article(ids: dict[str, str], doi: str, pmcid: str) -> bool:
    """파일 앞머리의 DOI 가 정확히 같고, PMCID 가 적혀 있으면 같아야 하며, 저자 원고가 아니어야 한다."""
    written = ids.get("pmc") or ids.get("pmcid") or ""
    return (ids.get("doi") == doi and written.removeprefix("pmc") in ("", pmcid[3:]) and "manuscript" not in ids)


def _open_rights(statement: str) -> bool:
    return bool(_OPEN_RE.search(statement)) and not _CLOSED_RE.search(statement)


def _passage(parts: list[str], query: str, unit: str) -> tuple[str | None, str]:
    """검색어가 가장 많이 나오는 문단(쪽)을 골라 (발췌, 위치)를 돌려준다. 제3자 자료 표시가 있는 곳은 뺀다."""
    words = [w for w in re.findall(r"[0-9a-z가-힣]{3,}", query.lower())]
    scored = [
        (sum(part.lower().count(w) for w in words), -index, part)
        for index, part in enumerate(parts, 1)
        if len(part.strip()) >= 80 and not _THIRD_PARTY_RE.search(part)
    ]
    if not scored:
        return None, ""
    score, negative, text = max(scored)
    if words and not score:
        return None, ""  # 검색어가 한 번도 없으면 근거로 올리지 않는다
    start = min((text.lower().find(w) for w in words if w in text.lower()), default=0)
    return _clean_text(text[max(start - 200, 0):]), f"{-negative}번째 {unit}"


def _scholarly(work: dict, *, text, locator, level, where, license_url, checks, version) -> dict | None:
    item = openalex_item(work)
    if item is None or not text:
        return None
    item.update(
        access_level=level, text=text, locator=locator, version=version, date=work.get("publication_date"),
        label=f"학술 {'초록' if level == 'abstract' else '원문'}({where})", checks=checks,
        party="저자의 해석", url=item.get("doi") or item["url"],
        terms=f"파일 안의 권리 선언 확인: {license_url} (발췌, 공백 정리, 길이 제한)",
    )
    return item


def _discover(client: httpx.Client, query: str, limit: int) -> tuple[list[dict], str | None]:
    """OpenAlex 는 논문 탐색에만 쓴다. 초록은 요청하지 않고 철회 논문은 뺀다."""
    params = {
        "search": query,
        "filter": f"is_oa:true,is_retracted:false,type:{OPENALEX_TYPES}",
        "per-page": limit,
        "select": "id,doi,display_name,publication_year,publication_date,authorships,language,type,"
                  "primary_location,locations,is_retracted",
    }
    api_key = setting("OPENALEX_API_KEY")
    extra_headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
    data, error = _safe_get_json(client, "https://api.openalex.org/works", params, extra_headers=extra_headers)
    if error or data is None:
        return [], error
    return [w for w in data.get("results") or [] if isinstance(w, dict) and not w.get("is_retracted")], None


def _doi(work: dict) -> str:
    found = _DOI_RE.search(str(work.get("doi") or ""))
    return found.group(0).lower() if found else ""


def _fetch_europepmc(client: httpx.Client, query: str, limit: int) -> tuple[list[dict], str | None]:
    works, error = _discover(client, query, limit * 5)
    if error:
        return [], f"discovery_{error}"
    by_doi = {_doi(w): w for w in works if _doi(w)}
    if not by_doi:
        return [], None
    asked = " OR ".join(f'DOI:"{doi}"' for doi in by_doi)
    data, error = _safe_get_json(
        client, "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        {"query": f"({asked}) AND OPEN_ACCESS:Y", "format": "json", "resultType": "lite", "pageSize": len(by_doi)},
    )
    if error or data is None:
        return [], error
    items: list[dict] = []
    failure = None
    for found in (data.get("resultList") or {}).get("result") or []:
        pmcid, doi = str(found.get("pmcid") or ""), str(found.get("doi") or "").lower()
        if not re.fullmatch(r"PMC\d+", pmcid) or doi not in by_doi:
            continue
        raw, error = _download(client, f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML")
        if raw is None:
            failure = f"download_{error}"
            continue
        markup = raw.decode("utf-8", errors="replace")
        parser = _Jats()
        parser.feed(markup)
        parser.close()
        rights = " ".join(parser.rights)
        # 다른 논문의 파일이 온 경우를 막으려 파일 안의 DOI 도 대조한다
        if not _open_rights(rights) or not _same_article(parser.ids, doi, pmcid):
            continue
        level, parts = ("fulltext", parser.body) if parser.body else ("abstract", parser.abstract)
        text, locator = _passage(parts, query, "문단")
        item = _scholarly(
            by_doi[doi], text=text, locator=f"{pmcid} {locator}", level=level, where="Europe PMC",
            license_url=_clean_text(rights, 200), checks="OpenAlex 철회 표시 없음, 정정 고지는 미확인",
            version="PMC 수록본(저자 원고 표시 없음)",
        )
        if item:
            items.append(item)
        if len(items) >= limit:
            break
    return items, None if items else failure


def _pdf_pages(raw: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(raw)) as document:
        pages = []
        for page in document.pages[:MAX_PDF_PAGES]:
            pages.append(page.extract_text() or "")
            page.close()  # 읽은 쪽의 캐시를 바로 비운다
        return pages


_LICENSES = {
    "cc-by-4.0": ("https://creativecommons.org/licenses/by/4.0/", r"creativecommons\.org/licenses/by/4\.0|creative commons attribution 4\.0"),
    "cc-by-3.0": ("https://creativecommons.org/licenses/by/3.0/", r"creativecommons\.org/licenses/by/3\.0|creative commons attribution 3\.0"),
    "cc0-1.0": ("https://creativecommons.org/publicdomain/zero/1.0/", r"creativecommons\.org/publicdomain/zero/1\.0|\bcc0 1\.0"),
}


def _zenodo_location(work: dict) -> tuple[str | None, str | None]:
    """OpenAlex 가 출판본이라고 가리킨 Zenodo (레코드 번호, 지목된 PDF 파일 이름)."""
    for location in work.get("locations") or []:
        if not isinstance(location, dict) or location.get("version") != "publishedVersion":
            continue
        links = f"{location.get('pdf_url')} {location.get('landing_page_url')}"
        record = _ZENODO_RE.search(links)
        if record:
            named = re.search(rf"zenodo\.org/records?/{record.group(1)}/files/([^\s?]+\.pdf)", links, re.IGNORECASE)
            return record.group(1), unquote(named.group(1)) if named else None
    return None, None


def _own_doi(pages: list[str], doi: str) -> bool:
    """첫 쪽에 적힌 DOI 가 대상 논문의 것 하나뿐인가. 다른 DOI 가 섞이면 어느 것이 자기 것인지 알 수 없다."""
    first = pages[0].lower() if pages else ""
    return {found.rstrip(".,;:]") for found in _DOI_RE.findall(first)} == {doi}


def _fetch_zenodo(client: httpx.Client, query: str, limit: int) -> tuple[list[dict], str | None]:
    """출판본 Zenodo 사본의 PDF 를, 같은 논문임이 확인될 때만 쪽 번호와 함께 발췌한다.

    동일성: OpenAlex 가 지목한 파일이고, 레코드 DOI 가 논문 DOI 와 같고, PDF 첫 쪽의 DOI 가 그것 하나여야 한다.
    """
    works, error = _discover(client, query, limit * 5)
    if error:
        return [], f"discovery_{error}"
    items: list[dict] = []
    failure = None
    for work in works:
        record, named = _zenodo_location(work)
        doi = _doi(work)
        if not record or not doi:
            continue
        data, error = _safe_get_json(client, f"https://zenodo.org/api/records/{record}", {})
        if data is None:
            failure = f"record_{error}"
            continue
        meta = data.get("metadata") or {}
        license_id = str((meta.get("license") or {}).get("id") or "").lower()
        pdfs = [str(f.get("key")) for f in data.get("files") or [] if str(f.get("key", "")).lower().endswith(".pdf")]
        same_record = str(data.get("doi") or meta.get("doi") or "").lower() == doi
        name = named if same_record and named in pdfs else None
        if meta.get("access_right") != "open" or not name or license_id not in _LICENSES:
            continue
        raw, error = _download(
            client, f"https://zenodo.org/api/records/{record}/files/{quote(name, safe='')}/content"
        )
        if raw is None:
            failure = f"download_{error}"
            continue
        try:
            pages = _pdf_pages(raw)
        except Exception:  # noqa: BLE001 - 깨진 PDF 는 종류를 따지지 않고 실패로 남긴다
            failure = "unreadable_file"
            continue
        head = " ".join(pages[:2])
        license_url, stated = _LICENSES[license_id]
        if not _own_doi(pages, doi) or not re.search(stated, head, re.IGNORECASE) or _CLOSED_RE.search(head):
            continue
        text, locator = _passage(pages, query, "쪽(PDF 순번)")
        item = _scholarly(
            work, text=text, locator=f"Zenodo {record} {locator}", level="fulltext", where="Zenodo",
            license_url=license_url, checks="OpenAlex 철회 표시 없음, 정정 고지는 미확인", version="출판본(DOI 대조)",
        )
        if item:
            items.append(item)
        if len(items) >= limit:
            break
    return items, None if items else failure


def fetch(
    query: str,
    official: str = "",
    limit: int = 2,
    client: httpx.Client | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """학술 검색어(query)로 개방 라이선스 원문을, 영어 공식문서 검색어(official)로 정부 문서를 읽는다.

    제공처 한 곳이 실패해도 나머지를 계속하고, (자료 목록, 시도 기록)을 돌려준다.
    """
    query, official = " ".join((query or "").split()), " ".join((official or "").split())
    if limit <= 0:
        return [], []
    limit = min(int(limit), MAX_LIMIT)
    tasks = []
    if official:
        tasks += [("govuk", _fetch_govuk, official), ("federal_register", _fetch_federal_register, official)]
    if query:
        tasks += [("europepmc", _fetch_europepmc, query), ("zenodo", _fetch_zenodo, query)]
    if not tasks:
        return [], []

    items: list[dict[str, Any]] = []
    attempts: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    # 운영체제 신뢰 저장소로 검증한다(인증서·호스트명 검증 유지, 기관 검사 인증서가 있는 PC 에서도 동작)
    active = client or httpx.Client(
        verify=ssl.create_default_context(), timeout=DEFAULT_TIMEOUT, follow_redirects=False
    )
    try:
        for provider, runner, words in tasks:
            try:
                found, error = runner(active, words, limit)
            except Exception:  # noqa: BLE001 - 제공처 1곳 오류가 전체 수집을 막지 않게 격리
                found, error = [], "unexpected_error"
            added = 0
            for item in found:
                key = (item["provider"], item["external_id"])
                if key not in seen:
                    seen.add(key)
                    items.append(item)
                    added += 1
            attempts.append(
                {"provider": provider, "ok": error is None or bool(found), "count": added, "error": error, "query": words}
            )
    finally:
        if client is None:
            active.close()
    return items, attempts
