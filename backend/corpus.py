"""내부 역사 원문(실록·삼국사기·승정원일기 발췌본) 검색 도구.

[원리] 벡터 DB 없이 gzip 파일을 한 줄(기사 하나)씩 읽어 검색어가 든 기사만 점수를 매긴다.
       메모리에는 상위 몇 건만 남는다.
[범위] data/corpus 는 배포에 포함되고 data/local(승정원일기)은 내 PC 에 있을 때만 검색한다.
"""

import gzip
import heapq
import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
FOLDERS = ("corpus", "local")
NAMES = {"sillok": "조선왕조실록", "sagi": "삼국사기", "sjw": "승정원일기"}
# 승정원일기 기사 ID 의 왕대 부호별 기준 연도(기준 + 재위년 = 서기). 인조 1년=1623, 효종 1년=1650
SJW_BASE = dict(zip("ABCDEFGHIJKL", (1622, 1649, 1659, 1674, 1720, 1724, 1776, 1800, 1834, 1849, 1863, 1906),
                    strict=True))
# 기사별 국편 공식 열람 주소(2026-12-15 접속 확인). 이용자가 원문·국역을 직접 대조하는 링크이며 국역은 수집하지 않는다.
VIEWERS = {"sillok": "https://sillok.history.go.kr/id/", "sagi": "https://db.history.go.kr/id/",
           "sjw": "https://sjw.history.go.kr/id/"}
EXCERPT = 700


def files() -> list[dict]:
    """가공 목록(manifest)에 적혀 있고 실제로 있는 파일. 이용조건·출처를 함께 붙인다."""
    found, held = [], set()
    for folder in FOLDERS:
        manifest = DATA / folder / "manifest.json"
        if not manifest.is_file():
            continue
        content = json.loads(manifest.read_text(encoding="utf-8"))
        for entry in content["files"]:
            path = DATA / entry["path"]
            # 배포본(corpus)과 내 PC 전체본(local)에 같은 묶음이 있으면 한 번만 읽는다
            if path.is_file() and (entry["collection"], entry["group"]) not in held:
                held.add((entry["collection"], entry["group"]))
                found.append({**entry, "file": path, "dataset": content["datasets"][entry["collection"]]})
    return found


def coverage() -> str:
    """지금 서버에서 검색할 수 있는 범위(프롬프트와 보고서에 그대로 쓴다)."""
    held: dict[str, list[str]] = {}
    for entry in files():
        names = held.setdefault(NAMES[entry["collection"]], [])
        if entry["reign"] not in names:
            names.append(entry["reign"])
    if not held:
        return "내부 원문 자료 없음"
    return " / ".join(f"{name}({', '.join(reigns)})" for name, reigns in held.items())


def _norm(term: str) -> str:
    return re.sub(r"\s+", "", term) if re.search(r"[㐀-鿿]", term) else " ".join(term.split())


def _excerpt(text: str, terms: list[str], size: int = EXCERPT) -> str:
    """검색어가 처음 나온 곳 앞뒤를 원문 그대로 잘라 낸다(인용 대조의 기준)."""
    places = [text.find(t) for t in terms if t in text]
    start = max(0, min(places, default=0) - size // 4)
    return text[start:start + size]


def _year(collection: str, article: dict) -> int | None:
    """기사의 서기 연도(음력 기준). 알 수 없으면 None."""
    if article.get("date", "")[:4].isdigit():
        return int(article["date"][:4])
    served = re.match(r"SJW-([A-L])(\d{2})", article["id"]) if collection == "sjw" else None
    return SJW_BASE[served[1]] + int(served[2]) if served else None


def search(terms: list[str], reigns: list[str] | None = None, limit: int = 5,
           years: tuple[int, int] | None = None) -> dict:
    """검색어(한자·한글)와 왕대로 기사를 찾는다. 왕대를 비우면 있는 자료 전체를 훑는다.

    years(시작, 끝)를 주면 그 기간 밖의 기사는 뺀다. 제목(국편 현대어 제목)에 든 검색어는 가중한다.

    반환: {"hits": [...], "searched": 훑은 파일의 왕대 이름들, "matched": 검색어가 든 기사 수}
    """
    terms = list(dict.fromkeys(t for t in (_norm(t) for t in terms or []) if len(t) >= 2))[:8]
    if not terms or limit <= 0:
        return {"hits": [], "searched": [], "matched": 0}
    wanted = [r.replace("실록", "").strip() for r in reigns or [] if r.strip()]
    if any("조선" in w for w in wanted):
        wanted = []
    targets = [
        f for f in files()
        if not wanted
        or (f["collection"] == "sagi" and any(w[:2] in ("삼국", "신라", "고구", "백제", "가야") for w in wanted))
        or any(f["reign"].startswith(w[:2]) for w in wanted)
    ]
    best: list = []  # (점수, 순번, 기사) 최소 힙. 상위 몇 건만 남긴다
    searched, matched, order = [], 0, 0
    for entry in targets:
        searched.append(f"{NAMES[entry['collection']]} {entry['edition'] or entry['reign']}")
        with gzip.open(entry["file"], "rt", encoding="utf-8") as handle:
            for line in handle:
                if not any(t in line for t in terms):
                    continue
                article = json.loads(line)
                text, title = article["text"], article["title"]
                counts = [text.count(t) + title.count(t) for t in terms]
                distinct = sum(1 for c in counts if c)
                if not distinct:
                    continue
                year = _year(entry["collection"], article)
                if years and entry["collection"] != "sagi" and not (year and years[0] <= year <= years[1]):
                    continue
                matched += 1
                order += 1
                # 여러 검색어가 함께 나온 기사를 먼저, 긴 기사는 조금 낮춘다
                titled = sum(1 for t in terms if t in title)  # 제목에 나온 기사는 그 일을 직접 다룬 것일 가능성이 높다
                score = distinct * 10 + titled * 8 + sum(min(c, 5) for c in counts) - len(text) / 4000
                item = (score, -order, entry, article)
                if len(best) < limit * 4:
                    heapq.heappush(best, item)
                else:
                    heapq.heappushpop(best, item)
    hits, seen = [], set()
    for _, _, entry, article in sorted(best, key=lambda b: (-b[0], -b[1])):
        # 광해군일기 두 판본의 같은 날 같은 제목 기사는 독립 근거 두 건으로 세지 않는다
        key = (entry["reign"], article["date"], article["title"])
        if entry["reign"] != "광해군" or not article["title"]:
            key = (entry["group"], article["id"])
        if key in seen:
            continue
        seen.add(key)
        hits.append(_hit(entry, article, _excerpt(article["text"], terms)))
        if len(hits) == limit:
            break
    return {"hits": hits, "searched": searched, "matched": matched}


def _hit(entry: dict, article: dict, excerpt: str) -> dict:
    collection = entry["collection"]
    date = re.sub(r"L0$", " (음력)", article["date"])
    date = re.sub(r"L1$", " (음력 윤달)", date)
    # 승정원일기는 날짜 칸이 비어 있어 기사 ID(왕대-재위년 2·월 2·윤달 1·일 2)에서 읽는다
    served = re.match(r"SJW-[A-Z](\d{2})(\d{2})(\d)(\d{2})", article["id"]) if collection == "sjw" else None
    if served and not date:
        year, month, leap, day = served.groups()
        date = f"재위 {int(year)}년 {'윤' if leap != '0' else ''}{int(month)}월 {int(day)}일 (음력)"
    label = entry["edition"] or (f"{entry['reign']}실록" if collection == "sillok" else NAMES[collection])
    if collection == "sjw":
        label = f"승정원일기 {entry['reign']}대"
    return {
        "id": article["id"], "collection": collection, "file": entry["group"], "label": label,
        "title": article["title"], "date": date, "text": excerpt, "length": len(article["text"]),
        "url": VIEWERS[collection] + article["id"],
        "terms": f"국사편찬위원회, {entry['dataset']['license']}. 원문(한문), 국역 아님",
    }


def get_article(collection: str, group: str, article_id: str, around: str = "", size: int = 1200) -> str | None:
    """검색에서 나온 기사의 앞뒤 문맥을 더 길게 읽는다(원문 조회 도구)."""
    needle = f'"id": "{article_id}"'
    for entry in files():
        if (entry["collection"], entry["group"]) != (collection, group):
            continue
        with gzip.open(entry["file"], "rt", encoding="utf-8") as handle:
            for line in handle:
                if needle in line:
                    text = json.loads(line)["text"]
                    head = text.find(around[:40]) if around else 0
                    start = max(0, head - size // 4) if head >= 0 else 0
                    return text[start:start + size]
    return None
