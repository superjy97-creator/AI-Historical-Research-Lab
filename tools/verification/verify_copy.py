"""원본 폴더와 복사본의 파일 목록·크기·SHA256을 대조한다(파일 내용은 출력하지 않는다).

실행: .venv\\Scripts\\python.exe -m tools.verification.verify_copy <원본> <복사본> [결과 JSON]
"""

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def listing(root: Path) -> dict[str, int]:
    return {
        str(p.relative_to(root)): p.stat().st_size
        for p in root.rglob("*")
        if p.is_file() and not p.is_symlink()
    }


def main(src: Path, dst: Path, out: Path | None) -> int:
    a, b = listing(src), listing(dst)
    missing = sorted(set(a) - set(b))
    extra = sorted(set(b) - set(a))
    common = sorted(set(a) & set(b))
    size_diff = [k for k in common if a[k] != b[k]]

    def check(rel: str) -> tuple[str, bool]:
        try:
            return rel, sha256(src / rel) == sha256(dst / rel)
        except OSError:
            return rel, False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(check, [k for k in common if k not in set(size_diff)]))
    hash_diff = sorted(rel for rel, ok in results if not ok)
    report = {
        "원본_파일수": len(a), "복사본_파일수": len(b),
        "원본_바이트": sum(a.values()), "복사본_바이트": sum(b.values()),
        "누락": missing, "추가(복사본에만)": extra, "크기_불일치": size_diff, "해시_불일치": hash_diff,
        "해시_대조_파일수": len(results),
    }
    summary = {k: (len(v) if isinstance(v, list) else v) for k, v in report.items()}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if out:
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if not (missing or size_diff or hash_diff) else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 else None))
