"""개발팀 기록의 보존 점검·반영 도구(원본 ↔ 로컬 ↔ 클라우드 대조). 값은 출력하지 않고 건수만 보인다.

기존 `scripts.collect_dev` 의 수집·마스킹·중복 방지·가명화를 그대로 쓰며, 아래 범위 제어만 더한다.
- --since/--until(KST 날짜): 이 범위의 메시지·일지만 다룬다(생략하면 전체 기간).
- 보류 목록(--hold-file): 사용자가 판단하기 전까지 클라우드로 보내지 않을 원본 ID(줄마다 하나, Git 제외 폴더에 둔다).
- 일지는 지금 파일에 있는 판본(현행)만 클라우드 후보로 쓴다. 로컬의 옛 판본은 보내지 않는다.

사용(프로젝트 루트에서)
  점검(쓰기 없음):          .venv\\Scripts\\python.exe -m tools.verification.preserve_dev audit
  로컬 반영:                .venv\\Scripts\\python.exe -m tools.verification.preserve_dev local
  클라우드 검토(쓰기 없음):  .venv\\Scripts\\python.exe -m tools.verification.preserve_dev cloud-plan
  클라우드 전송:            .venv\\Scripts\\python.exe -m tools.verification.preserve_dev cloud-send <지문>
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv

from backend.db import connect, load_settings
from scripts import collect_dev as cd

load_dotenv(ROOT / ".env")
HOLD_DEFAULT = ROOT / "tools" / "ai_workspace" / "collect" / "cloud_hold.txt"
TABLES = ("개발_대화", "개발_메시지", "개발_기록")


def to_utc(day: str | None) -> datetime | None:
    if not day:
        return None
    y, m, d = map(int, day.split("-"))
    return datetime(y, m, d, tzinfo=cd.KST).astimezone(UTC).replace(tzinfo=None)


def in_range(when: datetime, since: datetime | None, until: datetime | None) -> bool:
    return (since is None or when >= since) and (until is None or when < until)


def counts(team: str) -> dict[str, int]:
    connection = connect(team)
    try:
        cursor = connection.cursor()
        out = {}
        for table in TABLES:
            cursor.execute(f"SELECT COUNT(*) FROM `{table}`")  # noqa: S608 - 고정 표 이름
            out[table] = cursor.fetchone()[0]
        return out
    finally:
        connection.close()


def kst_day(when: datetime) -> str:
    return (when + timedelta(hours=9)).date().isoformat()


def scoped(batch: cd.Batch, since, until) -> cd.Batch:
    batch.messages = [m for m in batch.messages if in_range(m.occurred, since, until)]
    batch.records = [r for r in batch.records if in_range(r.occurred, since, until)]
    return batch


def load_hold(path: Path) -> set[str]:
    """보류 목록은 필수다. 없거나 비어 있으면 보류 대상이 다시 후보가 되므로 멈춘다(fail-closed)."""
    if not path.is_file():
        raise SystemExit("보류 목록 파일이 없어 중단합니다(--hold-file 확인). 보류분이 후보에 섞이는 것을 막기 위함입니다")
    hold = {line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()}
    if not hold:
        raise SystemExit("보류 목록이 비어 있어 중단합니다")
    return hold


def require_stable_journals() -> None:
    """수정한 지 10분이 안 된 일지가 있으면 현행 절을 알 수 없으므로 후보·지문을 만들지 않는다."""
    now = datetime.now(UTC).replace(tzinfo=None)
    for path in cd.RECORDS_DIR.glob("개발일지_*.md"):
        modified = datetime.fromtimestamp(path.stat().st_mtime, UTC).replace(tzinfo=None)
        if now - modified < cd.STABLE_AFTER:
            raise SystemExit(f"{path.name} 이(가) 아직 안정화되지 않았습니다(수정 10분 이내). 잠시 뒤 다시 실행하세요")


def cloud_batch(mask: cd.Masker, since, until, hold: set[str]) -> cd.Batch:
    """클라우드 전송 후보: 로컬 확정분 중 범위·현행 일지·보류 목록·비식별 검사를 모두 통과한 것."""
    require_stable_journals()
    plan = cd._cloud_plan(mask, False)
    current = cd.Batch()
    cd.collect_records(current, mask, datetime.now(UTC).replace(tzinfo=None), cd.RECORDS_DIR)
    now_origins = {r.origin for r in current.records}
    plan.messages = [m for m in plan.messages if in_range(m.occurred, since, until) and m.origin not in hold]
    plan.records = [
        r for r in plan.records if in_range(r.occurred, since, until) and r.origin in now_origins and r.origin not in hold
    ]
    # 후보 메시지의 부모 대화만 남긴다(범위 밖 대화를 새로 넣지 않는다)
    parents = {m.conv_key for m in plan.messages}
    plan.conversations = {key: conv for key, conv in plan.conversations.items() if key in parents}
    return cd._with_cloud_aliases(plan, mask.cloud_id_key)


def audit(args, mask) -> None:
    since, until = to_utc(args.since), to_utc(args.until)
    source = scoped(cd.gather(mask), since, until)
    print("원본(수집 대상):", cd.summary(source))
    print("원본 메시지 날짜별:", sorted(Counter(kst_day(m.occurred) for m in source.messages).items()))
    local = connect("dev")
    try:
        cursor = local.cursor()
        cursor.execute("SELECT `원본_ID` FROM `개발_메시지`")
        have_m = {row[0] for row in cursor.fetchall()}
        cursor.execute("SELECT `원본_ID` FROM `개발_기록` WHERE `원본_ID` IS NOT NULL")
        have_r = {row[0] for row in cursor.fetchall()}
    finally:
        local.close()
    miss_m = [m for m in source.messages if m.origin not in have_m]
    miss_r = [r for r in source.records if r.origin not in have_r]
    print(f"로컬 누락: 메시지 {len(miss_m)}, 일지 절 {len(miss_r)}")
    print("로컬 건수:", counts("dev"))
    print("클라우드 건수:", counts("cloud_dev"))
    bundle = cloud_batch(mask, since, until, load_hold(Path(args.hold_file)))
    print("클라우드 후보(보류 제외·검사 통과):", cd.summary(bundle))


def local_apply(args, mask) -> None:
    since, until = to_utc(args.since), to_utc(args.until)
    require_stable_journals()
    batch = scoped(cd.gather(mask), since, until)
    print("대상:", cd.summary(batch))
    print("반영 전:", counts("dev"))
    result = cd.store("local", batch)
    cd.report("로컬", result)
    print("반영 후:", counts("dev"))
    if not result.clean:
        raise SystemExit("충돌 또는 대화 매핑 실패가 있습니다(확인 필요)")


def cloud_run(args, mask) -> None:
    since, until = to_utc(args.since), to_utc(args.until)
    bundle = cloud_batch(mask, since, until, load_hold(Path(args.hold_file)))
    settings = load_settings("cloud_dev")
    mark = cd.fingerprint(bundle, settings)
    print("전송 후보:", cd.summary(bundle), "지문", mark)
    print("전송 전 클라우드:", counts("cloud_dev"))
    if args.mode == "cloud-plan":
        path = cd.BUNDLE_PATH.with_name(f"preserve_{mark}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(cd.bundle_text(bundle), encoding="utf-8")
        print("검토 파일 저장(내용 미출력):", path.name)
        return
    if args.fingerprint != mark:
        print("지문 불일치: 전송하지 않음(cloud-plan 으로 다시 검토)")
        raise SystemExit(1)
    result = cd.store("cloud", bundle, settings)
    cd.report("클라우드", result)
    print("전송 후 클라우드:", counts("cloud_dev"))
    if not result.clean:
        raise SystemExit("충돌 또는 대화 매핑 실패가 있습니다(확인 필요)")


def main() -> int:
    parser = argparse.ArgumentParser(description="개발팀 기록 보존 점검·반영")
    parser.add_argument("mode", choices=("audit", "local", "cloud-plan", "cloud-send"))
    parser.add_argument("fingerprint", nargs="?", help="cloud-send 에 필요한 검토 지문")
    parser.add_argument("--since", help="시작 날짜(KST, YYYY-MM-DD, 포함)")
    parser.add_argument("--until", help="끝 날짜(KST, YYYY-MM-DD, 미포함)")
    parser.add_argument("--hold-file", default=str(HOLD_DEFAULT), help="클라우드로 보내지 않을 원본 ID 목록")
    args = parser.parse_args()
    if args.mode == "cloud-send" and not args.fingerprint:
        print("cloud-send 에는 검토 지문이 필요합니다")
        return 1
    mask = cd.make_masker(identities=cd._local_identities())
    if args.mode == "audit":
        audit(args, mask)
    elif args.mode == "local":
        local_apply(args, mask)
    else:
        cloud_run(args, mask)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
