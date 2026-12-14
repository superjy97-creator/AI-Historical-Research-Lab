"""연구 검증 주제의 자료 검색·원문 확보·인용 검증을 AI 호출과 DB 없이 점검한다.

실행: python -m tools.verification.reference_check
외부 자료 서버에는 아래 주제 검색어만 보낸다. 접속 실패는 실패로 적고 인증서 검증은 끄지 않는다.
P(본문 발췌)·A(초록만)·S(서지만)를 따로 센다. 대표 발췌가 주제와 직접 관련 있는지는 사람이 판단한다.
"""

from backend import corpus, research, sources, web_text

# (주제, 왕대, 연도, 원문 검색어, 학술 검색어, 영·미 정부 문서 검색어)
TOPICS = (
    ("광해군 중립외교", ["광해군"], (1618, 1623), ["姜弘立", "深河", "胡差"], "Gwanghaegun diplomacy Ming Qing", ""),
    ("정묘호란", ["인조"], (1627, 1627), ["丁卯", "奴賊", "江都", "정묘", "화친"], "1627 Manchu invasion Korea", ""),
    ("병자호란", ["인조"], (1636, 1637), ["丙子", "南漢", "和議", "남한산성", "화친"], "1636 Manchu invasion Joseon", ""),
    ("북벌론", ["효종"], (1649, 1659), ["北伐", "復讎", "雪恥", "북벌"],
     "Joseon northern expedition Hyojong", ""),
    ("북벌론 비판", ["효종", "현종"], (1649, 1660), ["養兵", "復讎", "雪恥", "양병", "민생"],
     "criticism of Joseon northern expedition", ""),
    ("현실론", ["효종", "현종", "숙종"], (1649, 1690), ["和好", "事大", "淸國", "사대", "청나라"],
     "Joseon Qing relations pragmatism", ""),
    ("북학론", ["영조", "정조"], (1750, 1800), ["北學", "中國之法", "用車", "甓", "수레", "벽돌"],
     "Northern Learning Bukhak Joseon", ""),
    ("러시아·우크라이나 전쟁", [], None, [], "Russia Ukraine war", "Russia Ukraine war"),
    ("미국·이란 갈등", [], None, [], "United States Iran conflict", "Iran nuclear sanctions"),
)


def _items(passages: list[dict]) -> list[dict]:
    return [{"mark": f"{'A' if p.get('access_level') == 'abstract' else 'P'}{n}", "excerpt": p["text"]}
            for n, p in enumerate(passages, 1)]


def _quote_check(items: list[dict]) -> str:
    """확보한 발췌마다 맞는 인용 하나와 지어낸 인용 하나를 넣어, 맞는 것만 남는지 본다."""
    good = "\n".join(f"발췌에 이렇게 적혀 있다: 「{i['excerpt'][:12].strip()}」 [{i['mark']}]." for i in items
                     if "」" not in i["excerpt"][:12])
    bad = "\n".join(f"자료에 없는 말: 「존재하지 않는 인용문」 [{i['mark']}]." for i in items)
    _, _, accepted = research.enforce_evidence(f"## 본론\n{good}\n", items)
    _, _, rejected = research.enforce_evidence(f"## 본론\n{bad}\n", items)
    return f"맞는 인용 {len(accepted)}/{len(items)}건 인정, 지어낸 인용 {len(rejected)}건 인정"


def main() -> None:
    shipped = {f["group"] for f in corpus.files() if f["path"].startswith("corpus/")}
    for name, reigns, years, terms, web, official in TOPICS:
        print(f"\n=== {name}")
        passages = []
        if terms:
            result = corpus.search(terms, reigns, limit=3, years=years)
            passages += result["hits"]
            print(f"  내부 사료: {len(result['hits'])}건 발췌 (검색어 일치 {result['matched']}건)")
            for hit in result["hits"]:
                where = "배포 포함" if hit["file"] in shipped else "내 PC 에만 있음"
                print(f"    - {hit['label']} {hit['date']} {hit['id']} [{where}] {hit['title'][:40]}")
        found, attempts = web_text.fetch(web, official, limit=2)
        for attempt in attempts:
            state = f"{attempt['count']}건" if attempt["ok"] else f"실패({attempt['error']})"
            print(f"  원문 {attempt['provider']}: {state}")
        for item in found:
            if item.get("text"):
                print(f"    - {item['access_level']} | {item['title'][:60]} | {item.get('locator')} | {item['url']}")
        passages += [item for item in found if item.get("text")]
        listed, search_attempts = sources.search(web, limit=4)
        failed = [a["error"] for a in search_attempts if not a["ok"]]
        items = _items(passages)
        counts = [sum(i["mark"][0] == kind for i in items) for kind in "PA"]
        bibliography = f"실패({failed[0]})" if failed else f"{len(listed)}건"
        print(f"  합계 P {counts[0]} / A {counts[1]} / S(서지, 근거 아님) {bibliography}")
        print("  " + (_quote_check(items) if items else "인용 검증 대상 없음(근거 부족)"))


if __name__ == "__main__":
    main()
