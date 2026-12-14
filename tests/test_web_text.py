"""backend/web_text.py 공식 문서·초록 수집과 보고서 근거 규칙 시험(네트워크 호출 없음)."""

from __future__ import annotations

import json
import ssl

import httpx
import pytest

from backend import research, web_text


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)


def _official(request: httpx.Request) -> httpx.Response:
    host, path = request.url.host, request.url.path
    if host == "www.gov.uk" and path == "/api/search.json":
        return httpx.Response(200, json={"results": [
            {"link": "//evil.example.com/x"}, {"link": "https://evil.example.com/y"},
            {"link": "/government/news/withdrawn"}, {"link": "/government/news/statement"},
        ]})
    if path == "/api/content/government/news/withdrawn":
        return httpx.Response(200, json={"title": "철회", "withdrawn_notice": {"explanation": "x"},
                                         "details": {"body": "<p>old</p>"}})
    if path == "/api/content/government/news/statement":
        return httpx.Response(200, json={
            "title": "Statement on Iran", "public_updated_at": "2025-06-01T00:00:00Z",
            "links": {"organisations": [{"title": "Foreign Office"}]},
            "details": {"body": "<style>x{}</style><p>The UK calls for <b>restraint</b> on Iran sanctions.</p>"},
        })
    if path == "/api/v1/documents.json":
        return httpx.Response(200, json={"results": [
            {"document_number": "2025-1", "title": "Sanctions rule", "type": "Rule",
             "publication_date": "2025-03-02", "agencies": [{"name": "Treasury Department"}],
             "citation": "90 FR 100", "html_url": "https://www.federalregister.gov/d/2025-1",
             "body_html_url": "https://www.federalregister.gov/documents/full_text/html/2025-1.html",
             "pdf_url": "https://www.govinfo.gov/a.pdf"},
            {"document_number": "2025-2", "title": "밖의 주소", "body_html_url": "https://evil.example.com/b"},
        ]})
    if path.endswith("2025-1.html"):
        return httpx.Response(200, text="<p>AGENCY: Treasury.</p><p>SUMMARY: Adds persons to the Iran list.</p>")
    return httpx.Response(404)


def test_공식_문서_본문만_읽고_허용_밖_주소와_철회_문서는_버린다(monkeypatch):
    monkeypatch.delenv("AHRL_OPENALEX_ABSTRACTS", raising=False)
    seen: list[str] = []

    def handler(request):
        seen.append(request.url.host)
        assert "authorization" not in request.headers and "@" not in request.headers["user-agent"]
        return _official(request)

    with _client(handler) as client:
        items, attempts = web_text.fetch("", "Iran sanctions", limit=2, client=client)

    assert set(seen) == {"www.gov.uk", "www.federalregister.gov"}
    assert [a["provider"] for a in attempts] == ["govuk", "federal_register"]
    gov, register = items
    assert gov["text"] == "The UK calls for restraint on Iran sanctions." and gov["authors"] == "Foreign Office"
    assert gov["access_level"] == "fulltext" and "Open Government Licence v3.0" in gov["terms"]
    assert register["text"].startswith("SUMMARY:") and register["citation"] == "90 FR 100"
    assert register["date"] == "2025-03-02" and "비공식 판본" in register["terms"]


def test_접속_실패는_제공처별로_남기고_빈_검색어는_호출하지_않는다():
    def handler(request):
        raise httpx.ConnectError("certificate verify failed")

    with _client(handler) as client:
        items, attempts = web_text.fetch("", "Ukraine", client=client)
        assert web_text.fetch("", "  ", client=client) == ([], [])
        assert web_text._safe_get_json(client, "http://www.gov.uk/api", {}) == (None, "blocked_host")
        assert web_text._safe_get_html(client, "https://evil.example.com/") == (None, "blocked_host")

    assert items == [] and [a["error"] for a in attempts] == ["network_error"] * 2


BODY = "Sanctions on Iran were tightened after the talks collapsed, and the author argues they changed little. " * 2
CC_BY = "http://creativecommons.org/licenses/by/4.0/"


def _jats(license_url: str, doi: str = "10.1000/x") -> str:
    return (f'<article><front><article-meta><article-id pub-id-type="doi">{doi}</article-id><permissions>'
            f'<license xlink:href="{license_url}"><license-p>open</license-p></license></permissions>'
            f"<abstract><p>Abstract text.</p></abstract></article-meta></front>"
            f"<body><p>Short.</p><p>{BODY}</p></body></article>")


PDF_HEAD = f"Title doi:10.1000/x. Creative Commons Attribution 4.0 International License {CC_BY}"


def _scholar(xml: str, fail_path: str = ""):
    work = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1000/x", "display_name": "Paper",
            "publication_date": "2025-01-02", "locations": [
                {"version": "publishedVersion", "landing_page_url": "https://zenodo.org/records/7",
                 "pdf_url": "https://zenodo.org/records/7/files/a.pdf"}]}

    def handler(request):
        path = request.url.path
        if fail_path and fail_path in path:
            raise httpx.ConnectError("certificate verify failed")
        if request.url.host == "api.openalex.org":
            assert "abstract" not in str(request.url) and "is_retracted:false" in request.url.params["filter"]
            return httpx.Response(200, json={"results": [work]})
        if path.endswith("/rest/search"):
            return httpx.Response(200, json={"resultList": {"result": [{"doi": "10.1000/x", "pmcid": "PMC9"}]}})
        if path.endswith("/PMC9/fullTextXML"):
            return httpx.Response(200, text=xml)
        if path == "/api/records/7":
            return httpx.Response(200, json={
                "doi": "10.1000/x", "files": [{"key": "a.pdf"}],
                "metadata": {"access_right": "open", "license": {"id": "cc-by-4.0"}},
            })
        if path == "/api/records/7/files/a.pdf/content":
            return httpx.Response(200, content=b"pdf")
        return httpx.Response(404)

    return handler


def test_학술_원문은_직접_받은_파일의_권리_선언이_있어야_하고_위치를_남긴다(monkeypatch):
    pages = [PDF_HEAD, BODY]
    monkeypatch.setattr(web_text, "_pdf_pages", lambda raw: pages)
    with _client(_scholar(_jats(CC_BY))) as client:
        items, attempts = web_text.fetch("Iran sanctions", client=client)
    assert [a["provider"] for a in attempts] == ["europepmc", "zenodo"]
    pmc = items[0]
    assert pmc["access_level"] == "fulltext" and pmc["locator"] == "PMC9 2번째 문단"
    assert pmc["date"] == "2025-01-02" and pmc["label"] == "학술 원문(Europe PMC)"
    # 같은 DOI 는 한 번만 센다
    assert len(items) == 1


@pytest.mark.parametrize("xml", [
    _jats("http://creativecommons.org/licenses/by-nc/4.0/"), _jats("https://example.org/own"),
    _jats(CC_BY, doi="10.9000/other"),
])
def test_권리_선언이_다르거나_다른_논문_파일이면_근거로_올리지_않는다(xml, monkeypatch):
    monkeypatch.setattr(web_text, "_pdf_pages", lambda raw: ["no licence here", BODY])
    with _client(_scholar(xml)) as client:
        items, _ = web_text.fetch("Iran sanctions", client=client)
    assert items == []


@pytest.mark.parametrize("xml", [
    _jats(CC_BY, doi="10.9000/other").replace("</article>", "<back><ref-list><p>10.1000/x</p></ref-list></back></article>"),
    _jats("https://example.org/own").replace(
        "<body>", f'<body><fig><permissions><license xlink:href="{CC_BY}"/></permissions></fig>'),
    _jats(CC_BY).replace("<permissions>", '<article-id pub-id-type="manuscript">N1</article-id><permissions>'),
])
def test_참조목록의_DOI나_그림의_권리는_논문_전체의_것이_아니다(xml, monkeypatch):
    monkeypatch.setattr(web_text, "_pdf_pages", lambda raw: ["nothing", BODY])
    with _client(_scholar(xml)) as client:
        items, _ = web_text.fetch("Iran sanctions", client=client)
    assert items == []


@pytest.mark.parametrize("head", [
    PDF_HEAD.replace("10.1000/x", "10.9000/other"), PDF_HEAD.replace("10.1000/x", "10.1000/x2"),
    "Title doi:10.1000/x. all rights reserved",
])
def test_Zenodo_PDF가_같은_논문이_아니거나_권리_선언이_없으면_버린다(head, monkeypatch):
    monkeypatch.setattr(web_text, "_pdf_pages", lambda raw: [head, BODY])
    with _client(_scholar("<article/>")) as client:
        items, _ = web_text.fetch("Iran sanctions", client=client)
    assert items == []


def test_원문_내려받기_실패는_0건_성공으로_기록하지_않는다():
    with _client(_scholar("<article/>", fail_path="fullTextXML")) as client:
        _, attempts = web_text.fetch("Iran sanctions", client=client)
    assert attempts[0] == {"provider": "europepmc", "ok": False, "count": 0,
                           "error": "download_network_error", "query": "Iran sanctions"}
    with _client(_scholar("<article/>", fail_path="/content")) as client:
        _, attempts = web_text.fetch("Iran sanctions", client=client)
    assert attempts[1]["error"] == "download_network_error" and not attempts[1]["ok"]


def test_큰_파일은_받지_않고_색인_초록_수집은_없다(monkeypatch):
    monkeypatch.setattr(web_text, "MAX_FILE_BYTES", 10)
    with _client(lambda request: httpx.Response(200, content=b"x" * 11)) as client:
        assert web_text._download(client, "https://zenodo.org/api/records/7/files/a.pdf/content") == (None, "too_large")
    assert not hasattr(web_text, "_fetch_openalex_abstracts")


def test_서지만_본_자료는_근거에서_빼고_참고문헌은_코드가_만든다():
    draft = (
        "# 제목\n## 초록\n요약 문장이며 근거 번호를 요구하지 않는 절입니다. 길게 씁니다.\n"
        "## 본론\n- 정부는 자제를 촉구한다고 공식 성명에서 분명하게 밝혔습니다 [P1].\n"
        "- 제재가 협상을 이끌었다는 것은 서지 목록의 연구가 보여 줍니다 [S2].\n"
        "## 더 확인할 자료\n- 제재 연구 [S2]\n## 참고문헌\n- 모델이 지어낸 문헌\n"
    )
    body, lines, used = research.enforce_evidence(draft, [
        {"mark": "P1", "excerpt": "The UK calls for restraint."}, {"mark": "S2", "excerpt": None},
    ])
    assert "지어낸" not in body and "(S2: 서지만 확인, 근거 아님)" in body and "- 제재 연구 [S2]" in body
    assert used == {"P1"} and body.count("〔근거 미확인〕") == 1 and len(lines) == 2

    base = {"ref": None, "citation": None, "pdf": None, "doi": None, "venue": None, "date": None,
            "year": 2020, "authors": "저자", "url": "https://example.org"}
    items = [
        {**base, "mark": "P1", "provider": "govuk", "title": "Statement", "excerpt": "x", "terms": "OGL",
         "date": "2025-06-01", "venue": "GOV.UK"},
        {**base, "mark": "S2", "provider": "openalex", "title": "Study", "excerpt": None, "terms": "CC0",
         "doi": "https://doi.org/10.1000/x"},
    ]
    listed = research.references(items, {"P1"})
    cited, candidates = listed.split("## 추가 확인 후보")
    assert "### 공식 문서" in cited and "Statement. GOV.UK" in cited and "Study" not in cited
    assert "https://doi.org/10.1000/x [서지만 확인]" in candidates


def test_검색_요청의_공식문서_검색어를_읽는다():
    request = research.parse_request('{"reigns": [], "terms": [], "web": "a", "official": "Iran  sanctions"}', "질문")
    assert request["official"] == "Iran sanctions" and not request["fallback"]
    assert research.parse_request("", "광해군 중립외교")["official"] == ""


def test_없는_번호와_불일치_인용과_둘째_문장의_무근거_주장은_표시된다():
    draft = (
        "## 본론\n성명은 자제를 촉구했다고 분명히 밝혔습니다 [P1]. 그러나 이 조치가 전쟁을 끝냈다는 것도 사실입니다.\n"
        "없는 번호를 붙인 주장도 여기에 하나 있습니다 [P99].\n성명은 「total war」라고 분명히 선언했습니다 [P1].\n"
    )
    body, _, used = research.enforce_evidence(draft, [{"mark": "P1", "excerpt": "calls for restraint"}])
    assert "(P99: 목록에 없는 번호" in body and "(P1: 인용문 불일치" in body
    assert body.count("〔근거 미확인〕") == 3 and used == {"P1"}


def test_제3자_권리_표시가_있으면_본문을_저장하지_않는다():
    def handler(request):
        if request.url.path == "/api/search.json":
            return httpx.Response(200, json={"results": [{"link": "/a"}]})
        if request.url.path == "/api/content/a":
            return httpx.Response(200, json={"title": "T", "details": {
                "body": "<p>Third-party copyright. All rights reserved.</p>"}})
        return httpx.Response(404)

    with _client(handler) as client:
        items, _ = web_text.fetch("", "copyright", client=client)

    assert items[0]["access_level"] == "metadata" and "text" not in items[0]


def test_짧은_문장과_숫자_뒤_마침표로_근거_검사를_피하지_못한다():
    draft = (
        "## 본론\n정부가 전쟁을 시작했다.\n"
        "Unverified incident occurred in 2022. Actual text supports the latter sentence. [P1]\n"
        "회담은 1623. 3. 12.에 열렸다고 「가. 나」를 인용합니다 [P1].\n"
    )
    body, _, used = research.enforce_evidence(draft, [{"mark": "P1", "excerpt": "가. 나"}])
    assert "시작했다. 〔근거 미확인〕" in body and "in 2022. 〔근거 미확인〕" in body
    assert body.count("〔근거 미확인〕") == 2 and "「가. 나」" in body and used == {"P1"}


@pytest.mark.parametrize("markup", [
    '<a rel="license" href="https://example.org/l">terms</a><p>Text</p>',
    '<a href="https://creativecommons.org/licenses/by-nc-nd/4.0/">terms</a><p>Text</p>',
    "<p>Text</p>" + "<p>filler</p>" * 400 + "<p>Standard incorporated by reference.</p>",
])
def test_속성의_별도_라이선스와_뒤쪽의_편입_표시도_본문_근거에서_뺀다(markup):
    assert web_text._restricted(markup, incorporated=True)
    assert not web_text._restricted("<p>Plain government statement.</p>", incorporated=True)


@pytest.mark.parametrize("quote", ["「」", "「   」", "「자」", "「\t」"])
def test_빈_인용이나_한_글자_인용은_근거로_인정하지_않는다(quote):
    body, _, used = research.enforce_evidence(
        f"## 본론\n{quote}라고 기록되어 있다 [P1].\n", [{"mark": "P1", "excerpt": "자료에 적힌 글"}]
    )
    assert "(P1: 인용문 불일치" in body and used == set()


def test_빠진_학술_구성_절을_알린다():
    assert "한계" in research.missing_sections("## 초록\n## 연구 질문과 방법\n## 본론\n## 반론")[0]
    assert research.missing_sections("## 초록\n## 연구 질문과 방법\n## 본론\n## 반론\n## 한계") == []


def test_동일조건_라이선스는_쓰지_않고_철회_논문은_응답에서도_거른다(monkeypatch):
    assert not web_text._open_rights("Creative Commons Attribution (CC BY-SA 4.0) License")
    assert not web_text._open_rights("Creative Commons Attribution-ShareAlike 4.0 License")
    retracted = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1000/x",
                 "display_name": "Retracted", "is_retracted": True}

    with _client(lambda request: httpx.Response(200, json={"results": [retracted]})) as client:
        assert web_text._discover(client, "q", 3) == ([], None)
        assert research.sources.search("q", client=client)[0] == []


def test_딸린_심사문의_문단은_주_논문_발췌가_되지_않는다(monkeypatch):
    main = _jats(CC_BY).replace(BODY, "Unrelated main text without the query words at all. " * 3)
    xml = main.replace("</article>", f"<sub-article><body><p>{BODY}</p></body></sub-article></article>")
    monkeypatch.setattr(web_text, "_pdf_pages", lambda raw: ["nothing", BODY])
    with _client(_scholar(xml)) as client:
        items, _ = web_text.fetch("Iran sanctions", client=client)
    assert items == []


def test_다른_DOI가_섞인_PDF는_같은_논문으로_보지_않는다(monkeypatch):
    head = f"doi:10.9000/other See 10.1000/x for a prior example. {CC_BY}"
    monkeypatch.setattr(web_text, "_pdf_pages", lambda raw: [head, BODY])
    with _client(_scholar("<article/>")) as client:
        items, _ = web_text.fetch("Iran sanctions", client=client)
    assert items == []


def test_권리와_DOI가_맞는_Zenodo_출판본은_쪽_번호와_함께_받는다(monkeypatch):
    monkeypatch.setattr(web_text, "_pdf_pages", lambda raw: [PDF_HEAD, BODY])
    with _client(_scholar("<article/>")) as client:
        items, _ = web_text.fetch("Iran sanctions", client=client)
    assert items[0]["locator"] == "Zenodo 7 2번째 쪽(PDF 순번)"


def test_검색어와_관련_없는_정부_문서는_버리고_수집은_운영체제_저장소로_검증한다(monkeypatch):
    with _client(_official) as client:
        items, _ = web_text.fetch("", "Russia Ukraine war", client=client)
    assert items == []

    made = {}

    class Stop(Exception):
        pass

    def client(**options):
        made.update(options)
        raise Stop

    monkeypatch.setattr(web_text.httpx, "Client", client)
    with pytest.raises(Stop):
        web_text.fetch("", "Iran sanctions")
    context = made["verify"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert made["follow_redirects"] is False


def test_서지만_본_자료는_AI_에게_주는_목록에_넣지_않는다():
    items = [
        {"mark": "P1", "excerpt": "본문 발췌", "label": "자료", "date": None, "title": "제목"},
        {"mark": "S2", "excerpt": None, "title": "서지 제목"},
    ]
    listing = research._listing(items)
    assert "본문 발췌" in listing and "서지 제목" not in listing


def test_본문_요청_실패는_0건_성공으로_기록하지_않는다():
    def handler(request):
        if request.url.path == "/api/search.json" or request.url.path == "/api/v1/documents.json":
            return _official(request)
        raise httpx.ReadTimeout("slow")

    with _client(handler) as client:
        items, attempts = web_text.fetch("", "Iran sanctions", limit=2, client=client)
    assert items == []
    assert [a["ok"] for a in attempts] == [False, False]
    assert all(a["error"].startswith("body_") for a in attempts)


def test_관련성은_온전한_낱말로_판단하고_비교할_낱말이_없으면_버린다():
    assert not web_text._relevant("unrelated item", "UK US")
    assert not web_text._relevant("tell us about it in the uk", "UK US")
    assert web_text._relevant("The UK and US agreed", "UK US")
    assert not web_text._relevant("unrelated item", "of a")
    assert not web_text._relevant("Talks in Warsaw on Russia", "Russia war")
    assert web_text._relevant("Russian war aims", "Russia war")


def test_표의_자료_행과_주장형_소제목도_근거를_요구하고_면제는_절_제목_시작만_본다():
    items = [{"mark": "P1", "excerpt": "본문 발췌"}]
    draft = (
        "## 본론: 방법의 한계\n| 구분 | 내용 |\n|---|---|\n| 가 | 근거 있음 [P1] |\n| 나 | 근거 없음 |\n"
        "### 조선은 북벌을 포기했다\n### 북벌 준비\n## 한계\n보유 자료가 적다."
    )
    body, _, used = research.enforce_evidence(draft, items)
    assert used == {"P1"}
    assert "| 구분 | 내용 |\n" in body and "| 근거 있음 [P1] |" in body
    assert "근거 없음 〔근거 미확인〕 |" in body and "포기했다 〔근거 미확인〕" in body
    assert "### 북벌 준비\n" in body and body.endswith("보유 자료가 적다.")


def test_검색_요청의_연도는_형식이_맞을_때만_쓴다():
    ask = research.parse_request
    assert ask('{"terms": ["丁卯"], "years": [1627, 1628]}', "q")["years"] == (1627, 1628)
    assert ask('{"terms": ["丁卯"], "years": [1628, 1627]}', "q")["years"] is None
    assert ask('{"terms": ["丁卯"], "years": null}', "q")["years"] is None
    assert ask("", "정묘호란은 왜")["years"] == (1627, 1628)


def test_절_제목의_주장과_바깥_파이프_없는_표도_검사한다():
    items = [{"mark": "P1", "excerpt": "본문 발췌"}]
    draft = (
        "# 연구 제목\n## 조선이 승리했다\n## 방법은 조선의 승리를 가져왔다\n아무 근거 없는 단정.\n"
        "## 일본이 물러났다 [P1]\n연도 | 수치\n--- | ---\n1627 | 100000\n\n## 연구 질문과 방법\n면제 문장.\n"
        "## 참고문헌\n- 지어낸 문헌"
    )
    body, _, used = research.enforce_evidence(draft, items)
    assert used == {"P1"}
    assert "조선이 승리했다 〔근거 미확인〕" in body and "가져왔다 〔근거 미확인〕" in body
    assert "아무 근거 없는 단정. 〔근거 미확인〕" in body and "1627 | 100000 〔근거 미확인〕" in body
    assert "연도 | 수치\n--- | ---\n" in body and "# 연구 제목\n" in body
    assert body.count("면제 문장.") == 1 and "면제 문장. 〔" not in body and "지어낸" not in body


def test_표의_파이프_없는_한_셀_행도_빈_줄_전까지_검사한다():
    draft = "## 본론\n연도 | 수치\n--- | ---\n1627\n1637 | 100000\n\n## 한계\n면제."
    body, _, _ = research.enforce_evidence(draft, [])
    assert "1627 〔근거 미확인〕" in body and "1637 | 100000 〔근거 미확인〕" in body
    assert body.endswith("## 한계\n면제.")


def test_예전_주소로_저장된_내부_사료도_기사_링크로_보여_준다():
    extra = json.dumps({"level": "fulltext", "text": "斥和", "ref": ["sillok", "wpa", "wpa_10101001_001"]})

    class Cursor:
        def execute(self, *args):
            pass

        def fetchall(self):
            return [(1, "sillok", "제목", None, 1623, "https://www.data.go.kr/old", extra)]

    assert research._evidence(Cursor(), 1)[0]["url"] == "https://sillok.history.go.kr/id/wpa_10101001_001"
