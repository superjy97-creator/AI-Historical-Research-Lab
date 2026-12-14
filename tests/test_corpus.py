"""내부 원문 검색 도구와 인용 대조를 작은 가짜 자료로 확인한다."""

import gzip
import json

import pytest

from backend import corpus, research


@pytest.fixture()
def data(tmp_path, monkeypatch):
    folder = tmp_path / "corpus" / "sillok"
    folder.mkdir(parents=True)
    files = []
    for group, reign, edition in (("woa", "광해군", "중초본"), ("wob", "광해군", "정초본"), ("wpa", "인조", "")):
        article = {"id": f"{group}_1", "title": "가상 기사", "date": "1619-03-01L0", "text": "姜弘立降于奴賊"}
        with gzip.open(folder / f"{group}.jsonl.gz", "wt", encoding="utf-8") as handle:
            handle.write(json.dumps(article, ensure_ascii=False) + "\n")
        files.append({"path": f"corpus/sillok/{group}.jsonl.gz", "collection": "sillok", "group": group,
                      "reign": reign, "edition": edition})
    manifest = {"datasets": {"sillok": {"license": "시험", "url": "https://example.org"}}, "files": files}
    (tmp_path / "corpus" / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(corpus, "DATA", tmp_path)


def test_왕대로_거르고_광해_두_판본은_한_건으로_센다(data):
    result = corpus.search(["姜弘立", "奴賊"], ["광해군"])
    assert len(result["hits"]) == 1 and len(result["searched"]) == 2
    assert result["hits"][0]["date"] == "1619-03-01 (음력)"
    assert corpus.search(["姜弘立"], ["인조"])["hits"][0]["file"] == "wpa"
    assert corpus.search(["없는말"])["hits"] == [] and corpus.search([])["searched"] == []


def test_원문_조회는_검색된_기사만_돌려준다(data):
    assert corpus.get_article("sillok", "wpa", "wpa_1") == "姜弘立降于奴賊"
    assert corpus.get_article("sillok", "wpa", "없음") is None
    assert corpus.get_article("sillok", "../x", "wpa_1") is None


def test_인용_대조는_번호와_글자를_확인한다():
    items = [{"mark": "P1", "excerpt": "姜弘立降于奴賊"}]
    lines = "\n".join(research.check_quotes("「姜弘立降」 [P1] 그리고 「없는 말」 [P1], [S9]", items))
    assert "2건 중 발췌와 글자가 일치한 것 1건" in lines and "불일치" in lines and "S9" in lines


def test_검색_요청은_상한_안에서_읽고_깨지면_예비어를_쓴다():
    parsed = research.parse_request(
        '답: {"reigns":["인조","효종","현종","숙종","영조"],"terms":["丙子",3],"web":"Manchu war"}', "질문"
    )
    assert len(parsed["reigns"]) == 4 and parsed["terms"] == ["丙子"] and not parsed["fallback"]
    broken = research.parse_request("형식 아님", "병자호란의 원인은?")
    assert broken["fallback"] and broken["reigns"] == ["인조"]


def test_연도_필터는_실록_날짜와_승정원일기_재위년으로_거른다():
    year = corpus._year
    assert year("sillok", {"id": "wpa_1", "date": "1627-01-17L0"}) == 1627
    assert year("sjw", {"id": "SJW-A05010030-00000", "date": ""}) == 1627
    assert year("sjw", {"id": "SJW-B00050080-00000", "date": ""}) == 1649  # 즉위년
    assert year("sjw", {"id": "SJW-B01010010-00000", "date": ""}) == 1650
    assert year("sjw", {"id": "SJW-L01060250-00000", "date": ""}) == 1907  # 순종 원년
    assert year("sjw", {"id": "알수없음", "date": ""}) is None


def test_hit_links_to_official_article_page():
    entry = {"collection": "sjw", "group": "A01", "reign": "인조", "edition": "", "dataset": {"license": "시험"}}
    article = {"id": "SJW-A01030120-00200", "title": "", "date": "", "text": "反正"}
    assert corpus._hit(entry, article, "反正")["url"] == "https://sjw.history.go.kr/id/SJW-A01030120-00200"
