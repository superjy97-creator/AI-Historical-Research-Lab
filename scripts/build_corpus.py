"""공공데이터 역사 원문 ZIP 을 복사해 기사 단위 검색용 발췌본(gzip JSONL)으로 만든다.

[원리] 원본 ZIP 은 그대로 data/raw/ 에 복사(Git 제외)하고, 압축을 풀지 않은 채 XML 을 하나씩 읽는다.
[결과] data/corpus/ 는 배포용(실록·삼국사기), data/local/ 은 크기 때문에 내 PC 전용(승정원일기).
[이력] data/corpus/manifest.json 에 출처·이용조건·해시·문자 보정 내역을 남긴다.

실행: .venv\\Scripts\\python.exe -m scripts.build_corpus <원본 ZIP 이 있는 폴더>
"""

import gzip
import hashlib
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
LICENSE = "공공누리 제1유형(출처표시), 인공지능 학습용"
DATASETS = {
    "sillok": {
        "keyword": "조선왕조실록 정보_실록원문", "title": "조선왕조실록 정보_실록원문", "portal_id": "15053647",
        "folder": "corpus",
    },
    "sagi": {
        "keyword": "삼국사기 원문", "title": "한국사데이터베이스 정보_삼국사기 원문", "portal_id": "15053635",
        "folder": "corpus",
    },
    "sjw": {
        "keyword": "승정원일기 정보", "title": "승정원일기 정보", "portal_id": "15064218",
        "folder": "local",
    },
}
# 실록 파일 묶음 부호 -> 왕대 이름
SILLOK_REIGNS = {
    "waa": "태조", "wba": "정종", "wca": "태종", "wda": "세종", "wea": "문종", "wfa": "단종",
    "wga": "세조", "wha": "예종", "wia": "성종", "wja": "연산군", "wka": "중종", "wla": "인종",
    "wma": "명종", "wna": "선조", "wnb": "선조", "woa": "광해군", "wob": "광해군", "wpa": "인조",
    "wqa": "효종", "wra": "현종", "wrb": "현종", "wsa": "숙종", "wsb": "숙종", "wta": "경종",
    "wtb": "경종", "wua": "영조", "wva": "정조", "wwa": "순조", "wxa": "헌종", "wya": "철종",
}
EDITIONS = {
    "wna": "선조실록", "wnb": "선조수정실록", "woa": "광해군일기 중초본(태백산본)",
    "wob": "광해군일기 정초본(정족산본)", "wra": "현종실록", "wrb": "현종개수실록",
    "wsa": "숙종실록", "wsb": "숙종실록 보궐정오", "wta": "경종실록", "wtb": "경종수정실록",
}
MARK = ""  # XML 에 쓸 수 없는 문자참조를 바꿔 두는 임시 표시


def clean(raw: bytes) -> bytes:
    def fix(found):
        text = found.group(1)
        value = int(text[1:], 16) if text[:1] == b"x" else int(text)
        valid = value in (9, 10, 13) or 32 <= value <= 0xD7FF or 0xE000 <= value <= 0xFFFD or 0x10000 <= value <= 0x10FFFF
        return found.group(0) if valid else MARK.encode("utf-8")

    return re.sub(rb"&#(x[0-9A-Fa-f]+|\d+);", fix, raw)


def tidy(text: str) -> str:
    """XML 들여쓰기 때문에 낱말 중간에 끼는 줄바꿈과 한자 사이 공백을 없앤다."""
    joined = " ".join(re.sub(r"\s*\n\s*", "", text).split())
    return re.sub(r"(?<=[㐀-鿿、，。]) (?=[㐀-鿿])", "", joined)


def articles(root):
    for element in root.iter():
        if not re.fullmatch(r"level\d", element.tag):
            continue
        body = element.find("text")
        if body is None:
            continue
        paragraphs = [tidy("".join(p.itertext())) for p in body.iter("paragraph")]
        paragraphs = [p for p in paragraphs if p]
        if not paragraphs:
            continue
        title = element.find(".//mainTitle")
        date = element.find(".//dateOccured")
        yield {
            "id": element.get("id"),
            "title": "" if title is None else tidy("".join(title.itertext()))[:120],
            "date": "" if date is None else (date.get("date") or ""),
            "text": " ".join(paragraphs),
        }


def group_of(name: str) -> str:
    base = Path(name).name
    base = re.sub(r"\.sjw\.y\.xml$|_\d+\.xml$|\.xml$", "", base)
    return base.removeprefix("2nd_")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def copy_raw(source_dir: Path, keyword: str) -> Path:
    found = [p for p in source_dir.glob("*.zip") if keyword in p.name]
    if len(found) != 1:
        raise SystemExit(f"원본 ZIP 을 하나로 정할 수 없습니다: {keyword} ({len(found)}개)")
    RAW.mkdir(parents=True, exist_ok=True)
    target = RAW / found[0].name
    if not target.exists():
        shutil.copy2(found[0], target)  # 원본은 옮기지 않고 복사만 한다
    if target.stat().st_size != found[0].stat().st_size:
        raise SystemExit(f"복사본 크기가 원본과 다릅니다: {target.name}")
    return target


def build(collection: str, raw_zip: Path) -> tuple[list[dict], list[str]]:
    info = DATASETS[collection]
    out_dir = ROOT / "data" / info["folder"] / collection
    out_dir.mkdir(parents=True, exist_ok=True)
    files, failed = [], []
    with zipfile.ZipFile(raw_zip) as archive:
        groups: dict[str, list] = {}
        for member in archive.infolist():
            if member.filename.lower().endswith(".xml"):
                groups.setdefault(group_of(member.filename), []).append(member)
        for group, members in sorted(groups.items()):
            buffer = io.BytesIO()
            count, repaired, reign = 0, [], ""
            # mtime=0 이라 같은 원본이면 같은 해시가 나온다
            with gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0, compresslevel=9) as writer:
                for member in sorted(members, key=lambda m: m.filename):
                    try:
                        root = ElementTree.fromstring(clean(archive.read(member)))  # noqa: S314 - 엔티티 없는 공공데이터
                    except ElementTree.ParseError:
                        failed.append(f"{collection}/{Path(member.filename).name}")
                        continue
                    if collection == "sjw" and not reign:
                        head = " ".join(t.text or "" for t in list(root.iter("mainTitle"))[:3])
                        matched = re.search(r"(인조|효종|현종|숙종|경종|영조|정조|순조|헌종|철종|고종|순종)", head)
                        reign = matched.group(1) if matched else ""
                    for item in articles(root):
                        if MARK in item["text"] or MARK in item["title"]:
                            repaired.append(item["id"])
                            item = {key: value.replace(MARK, "□") for key, value in item.items()}
                        writer.write((json.dumps(item, ensure_ascii=False) + "\n").encode("utf-8"))
                        count += 1
            if not count:
                continue
            path = out_dir / f"{group}.jsonl.gz"
            path.write_bytes(buffer.getvalue())
            if collection == "sillok":
                reign = SILLOK_REIGNS.get(group, group)
            files.append({
                "path": path.relative_to(ROOT / "data").as_posix(), "collection": collection, "group": group,
                "reign": "삼국" if collection == "sagi" else reign,
                "edition": EDITIONS.get(group, ""), "articles": count, "repaired_ids": repaired,
                "sha256": hashlib.sha256(buffer.getvalue()).hexdigest(),
            })
    return files, failed


# 승정원일기 중 배포에 함께 담는 왕대(호란·북벌 시기). 나머지는 크기 때문에 내 PC 에만 둔다
DEPLOY_SJW = ("인조", "효종", "현종")


def publish_sjw() -> int:
    """local 의 선택 왕대를 corpus 로 복사하고 배포 목록에 적는다(원래 파일은 그대로 둔다)."""
    data = ROOT / "data"
    held = json.loads((data / "local" / "manifest.json").read_text(encoding="utf-8"))
    target = data / "corpus" / "manifest.json"
    shipped = json.loads(target.read_text(encoding="utf-8"))
    picked = [f for f in held["files"] if f["reign"] in DEPLOY_SJW]
    (data / "corpus" / "sjw").mkdir(exist_ok=True)
    for entry in picked:
        name = f"corpus/sjw/{Path(entry['path']).name}"
        shutil.copy2(data / entry["path"], data / name)
        entry["path"] = name
    shipped["files"] = [f for f in shipped["files"] if f["collection"] != "sjw"] + picked
    shipped["datasets"]["sjw"] = held["datasets"]["sjw"]
    target.write_text(json.dumps(shipped, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(picked)


def main() -> int:
    if sys.argv[1:] == ["--publish-sjw"]:
        print("배포본 승정원일기 파일", publish_sjw())
        return 0
    if len(sys.argv) != 2:
        print("사용법: python -m scripts.build_corpus <원본 ZIP 폴더>")
        return 2
    source_dir = Path(sys.argv[1])
    manifests = {"corpus": [], "local": []}
    datasets = {}
    failed_all = []
    for collection, info in DATASETS.items():
        raw_zip = copy_raw(source_dir, info["keyword"])
        files, failed = build(collection, raw_zip)
        failed_all += failed
        manifests[info["folder"]] += files
        datasets[collection] = {
            "title": info["title"], "provider": "교육부 국사편찬위원회", "license": LICENSE,
            "url": f"https://www.data.go.kr/data/{info['portal_id']}/fileData.do",
            "license_checked": "2026-12-15", "raw_file": raw_zip.name, "raw_sha256": sha256(raw_zip),
        }
        total = sum(f["articles"] for f in files)
        repaired = sum(len(f["repaired_ids"]) for f in files)
        print(collection, "파일", len(files), "기사", total, "문자 보정 기사", repaired, "파싱 실패", len(failed))
    rules = "XML paragraph 본문 추출, 줄바꿈·한자 사이 공백 제거, 쓸 수 없는 문자참조는 □ 로 바꾸고 기사 ID 기록"
    for folder, files in manifests.items():
        used = {f["collection"] for f in files}
        (ROOT / "data" / folder / "manifest.json").write_text(
            json.dumps(
                {"rules": rules, "datasets": {k: v for k, v in datasets.items() if k in used},
                 "files": files, "parse_failed": failed_all},
                ensure_ascii=False, indent=1,
            ),
            encoding="utf-8",
        )
    publish_sjw()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
