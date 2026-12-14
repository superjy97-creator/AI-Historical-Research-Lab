"""개발_기록 보정 도구(관리자 작업). 기본은 미리 보기이며 DB 를 바꾸지 않는다.

단계
  column  : 기록시각 열 2개 추가(db/130). ALTER 는 자동 확정된다.
  time    : docs/04_records/일지_기록시각.json 의 확인된 시각을 빈 칸에만 채운다. 발생시각은 고치지 않는다.
  mask    : 클라우드에 이미 올라간 행 중 지금의 검사에 걸리는 값만 [가림] 으로 바꾼다(클라우드 전용).
  restore : mask 가 적용 직전에 남긴 백업 파일로 되돌린다.
적용(--apply)은 미리 보기가 알려 준 --plan 지문(대상·행·값)이 같아야 하고, DB 이름 직접 입력과 관리자 계정 숨김
입력이 필요하며, 이전 값이 달라졌으면 전부 취소한다. 값·접속 주소는 출력하지 않는다.

  .venv\\Scripts\\python.exe -X utf8 -m tools.verification.record_fix --write-manifest
  .venv\\Scripts\\python.exe -X utf8 -m tools.verification.record_fix --rehearse
  .venv\\Scripts\\python.exe -X utf8 -m tools.verification.record_fix --target cloud --baseline
  .venv\\Scripts\\python.exe -X utf8 -m tools.verification.record_fix --target cloud --step time
  .venv\\Scripts\\python.exe -X utf8 -m tools.verification.record_fix --target cloud --step time --apply --plan <지문>
  .venv\\Scripts\\python.exe -X utf8 -m tools.verification.record_fix --target cloud --verify
  (--verify 는 가림 전·후를 저절로 판별한다. --step mask 나 --stage 를 주면 그 상태까지 요구한다)
"""

import argparse
import getpass
import hashlib
import io
import json
import re
import secrets
import sys
import tempfile
import unicodedata
import warnings
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import pymysql

from backend.db import connect_settings, load_settings
from scripts.collect_dev import (
    CLOUD_RISKS,
    LOG_NAME,
    ORCA_IN_TEXT,
    RECORDS_DIR,
    ROOT,
    _cloud_plan,
    _local_identities,
    cloud_risks,
    make_masker,
    open_target,
    split_sections,
    target_id,
)
from scripts.setup_cloud_schema import statements
from tools.verification.ddl_denial_throwaway import throwaway_server
from tools.verification.journal_times import first_write, tool_writes

MANIFEST = RECORDS_DIR / "일지_기록시각.json"
DDL = ROOT / "db" / "130_dev_record_time.sql"
BACKUP_DIR = ROOT / "tools" / "ai_workspace" / "record_fix"
SOURCE = "Orca 도구 기록(절 최초 작성)"
TAIL = r"[^\s`'\")\]|,]*"  # 걸린 부분에 이어 붙은 나머지(경로·주소의 뒷부분)까지 가린다
TEAM = {"local": "dev", "cloud": "cloud_dev"}
DBEAVER_SQL = ROOT / "tools" / "verification" / "dbeaver_time_check.sql"
ROWS = "SELECT `번호`,`원본_ID`,`요약`,`상세`,`참조` FROM `개발_기록` ORDER BY `번호`"


class Abort(Exception):
    """조건이 맞지 않아 아무것도 바꾸지 않고 멈춘다."""


def build_manifest(mask) -> list[dict]:
    writes, entries = tool_writes(), []
    for path in sorted(RECORDS_DIR.glob("개발일지_*.md")):
        if not LOG_NAME.match(path.name):
            continue
        headings = [heading for heading, _ in split_sections(path.read_text(encoding="utf-8"))]
        for heading in headings:
            found = first_write(writes, path.name, heading) if headings.count(heading) == 1 else None
            if found:
                section = hashlib.sha256(mask(heading).encode()).hexdigest()[:16]
                entries.append({
                    "원본_접두": f"devlog:{path.name}#{section}~1@",
                    "기록시각_UTC": found[0].astimezone(UTC).replace(tzinfo=None).isoformat(sep=" "),
                })
    return entries


def load_manifest() -> list[dict]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def redact(mask, value: str | None) -> str | None:
    if value is None or not cloud_risks(mask, value):
        return value
    text = mask(unicodedata.normalize("NFKC", unquote(value)))
    patterns = [*CLOUD_RISKS.values(), ORCA_IN_TEXT, *mask.cloud_names]
    patterns += [re.compile(rf"(?<!\w){re.escape(s)}(?!\w)") for s in mask.cloud_secrets]
    patterns += [re.compile(rf"(?<!\d){re.escape(p)}(?!\d)") for p in mask.cloud_ports]
    for regex in patterns:
        text = re.sub(f"(?:{regex.pattern.removeprefix('(?i)')}){TAIL}", "[가림]", text, flags=regex.flags)
    return text


def plan_time(cursor, manifest) -> list[tuple]:
    """(번호, 시각) 목록. 열이 아직 없으면 모든 대상 행을 센다."""
    cursor.execute("SHOW COLUMNS FROM `개발_기록` LIKE '기록시각'")
    empty = " AND `기록시각` IS NULL" if cursor.fetchone() else ""
    changes = []
    for entry in manifest:
        prefix = entry["원본_접두"]
        # 접두 전체를 글자 그대로 비교한다(LIKE 의 _ 와일드카드를 쓰지 않는다)
        cursor.execute(
            f"SELECT `번호` FROM `개발_기록` WHERE LEFT(`원본_ID`, %s) = %s{empty}",  # noqa: S608 - 고정 문자열
            (len(prefix), prefix),
        )
        changes += [(number, entry["기록시각_UTC"]) for (number,) in cursor.fetchall()]
    return changes


def apply_time(cursor, changes) -> int:
    done = 0
    for number, when in changes:
        done += cursor.execute(
            "UPDATE `개발_기록` SET `기록시각`=%s, `기록시각_근거`=%s WHERE `번호`=%s AND `기록시각` IS NULL",
            (when, SOURCE, number),
        )
    return done


def plan_mask(cursor, mask) -> list[dict]:
    cursor.execute(ROWS)
    changes = []
    for number, origin, *old in cursor.fetchall():
        new = [redact(mask, value) for value in old]
        if new != old:
            new[0] = new[0][:300]
            changes.append({"번호": number, "원본_ID": origin, "이전": old, "이후": new})
    return changes


def swap(cursor, changes, before: str, after: str) -> int:
    """이전 값 세 칸이 그대로인 행만 바꾸고 바꾼 건수를 돌려준다."""
    done = 0
    for c in changes:
        done += cursor.execute(
            "UPDATE `개발_기록` SET `요약`=%s, `상세`=%s, `참조`=%s WHERE `번호`=%s AND `원본_ID` <=> %s "
            "AND BINARY `요약` <=> BINARY %s AND BINARY `상세` <=> BINARY %s AND BINARY `참조` <=> BINARY %s",
            (*c[after], c["번호"], c["원본_ID"], *c[before]),
        )
    return done


def all_or_nothing(connection, expected: int, action) -> None:
    try:
        with connection.cursor() as cursor:
            done = action(cursor)
        if done != expected:
            raise Abort(f"바뀐 건수 {done}건이 예상 {expected}건과 달라 전부 취소했습니다")
    except BaseException:
        connection.rollback()
        raise
    connection.commit()


def ddl_statement() -> str:
    lines = DDL.read_text(encoding="utf-8-sig").splitlines()
    return "\n".join(line for line in lines if not line.startswith("--")).strip().rstrip(";")


def plan_id(settings: dict, step: str, changes) -> str:
    """검토한 계획의 지문: 대상 DB, 단계, 바꿀 행과 값이 모두 같아야 같다."""
    text = json.dumps([target_id(settings), step, changes], ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def admin_connection(target: str, settings: dict):
    """미리 보기와 같은 settings 의 대상에 관리자 계정으로 접속한다(설정을 다시 읽지 않는다)."""
    typed = input(f"[{target}] 적용할 DB 이름을 직접 입력하세요: ").strip()
    if typed != settings["database"]:
        raise Abort("DB 이름이 설정과 달라 접속하지 않았습니다")
    user = input("관리자 계정 이름: ").strip()
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("관리자 비밀번호(화면에 표시되지 않음): ")
    return connect_settings({**settings, "user": user, "password": password})


def run(args) -> None:
    if args.write_manifest:
        entries = build_manifest(make_masker(identities=_local_identities()))
        MANIFEST.write_text(json.dumps(entries, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"근거가 확인된 절 {len(entries)}개를 {MANIFEST.name} 에 기록했습니다")
        return
    mask = make_masker(identities=_local_identities())
    if args.rehearse:
        rehearse(mask)
        return
    if args.step in ("mask", "restore") and args.target != "cloud":
        raise Abort("가림과 복구는 클라우드 전용입니다")
    settings = load_settings(TEAM[args.target])  # 미리 보기와 적용이 같은 대상을 쓴다
    if args.baseline or args.verify:
        with connect_settings(settings) as connection, connection.cursor() as cursor:
            if args.baseline:
                save_baseline(args.target, settings, cursor, mask)
            elif verify(args.target, args.stage or ("mask" if args.step == "mask" else None), settings, cursor, mask):
                raise Abort("적용 결과 대조가 끝나지 않았습니다")
        return
    changes, unsafe = [], 0
    ddl = ddl_statement() if args.step == "column" else None  # 지문에 넣은 문장을 그대로 실행한다
    with connect_settings(settings) as connection, connection.cursor() as cursor:  # 미리 보기는 앱 계정 조회
        if args.step == "time":
            changes = plan_time(cursor, load_manifest())
        elif args.step == "mask":
            changes = plan_mask(cursor, mask)
            # 지금 전송 후보인 원본을 가리면 다음 동기화에서 로컬 원문과 충돌한다
            sendable = {r.origin for r in _cloud_plan(mask, False).records}
            unsafe = sum(c["원본_ID"] in sendable for c in changes)
        elif args.step == "restore":
            saved = json.loads(Path(args.backup).read_text(encoding="utf-8"))
            if saved["대상"] != target_id(settings):
                raise Abort("백업을 만든 DB 와 지금 대상이 다릅니다")
            changes = saved["행"]
    mark = plan_id(settings, args.step, ddl or changes)
    print(f"[미리 보기] 대상 {args.target}, 단계 {args.step}, 바꿀 행 {len(changes)}, 동기화 충돌 위험 {unsafe}")
    if not args.apply:
        print(f"DB 는 바꾸지 않았습니다. 이 계획만 적용: --apply --plan {mark}")
        return
    if unsafe or args.plan != mark:
        raise Abort("--plan 이 지금 계획과 다르거나 충돌 위험이 있어 접속하지 않았습니다")
    connection = admin_connection(args.target, settings)
    try:
        if args.step == "column":
            with connection.cursor() as cursor:
                cursor.execute(ddl)
        elif args.step == "time":
            all_or_nothing(connection, len(changes), lambda cursor: apply_time(cursor, changes))
        elif args.step == "mask":
            BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            backup = BACKUP_DIR / f"mask_backup_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
            saved = {"대상": target_id(settings), "행": changes}
            backup.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
            print(f"백업(원문 포함, Git 제외): {backup}")
            all_or_nothing(connection, len(changes), lambda cursor: swap(cursor, changes, "이전", "이후"))
        else:
            all_or_nothing(connection, len(changes), lambda cursor: swap(cursor, changes, "이후", "이전"))
    finally:
        connection.close()
    print("적용했습니다")


def read_rows(cursor) -> tuple[bool, dict[str, dict]]:
    """(기록시각 열이 있는지, {번호: 행})."""
    cursor.execute("SHOW COLUMNS FROM `개발_기록` LIKE '기록시각'")
    present = bool(cursor.fetchone())
    added = "`기록시각`,`기록시각_근거`" if present else "NULL,NULL"
    cursor.execute(
        f"SELECT `번호`,`원본_ID`,`발생시각`,`행위자`,`기록_종류`,`요약`,`상세`,`참조`,{added} "  # noqa: S608
        "FROM `개발_기록` ORDER BY `번호`"
    )
    return present, {
        str(r[0]): {"origin": r[1], "fixed": r[1:5], "text": r[5:8], "when": r[8], "source": r[9]}
        for r in cursor.fetchall()
    }


def mark_of(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, default=str).encode()).hexdigest()


def baseline_path(target: str) -> Path:
    return BACKUP_DIR / f"baseline_{target}.json"


def save_baseline(target: str, settings: dict, cursor, mask) -> None:
    """열을 더하기 전의 상태와 기대 결과를 지문으로 고정한다. 본문은 저장하지 않는다."""
    present, rows = read_rows(cursor)
    if present:
        raise Abort("이미 기록시각 열이 있어 적용 전 기준값을 만들 수 없습니다")
    manifest = load_manifest()
    expected = {
        number: str(datetime.fromisoformat(entry["기록시각_UTC"]))
        for entry in manifest
        for number, row in rows.items()
        if (row["origin"] or "").startswith(entry["원본_접두"])
    }
    masked = {}
    if target == "cloud":
        for change in plan_mask(cursor, mask):
            masked[str(change["번호"])] = mark_of(change["이후"])
    saved = {
        "대상": target_id(settings),
        "매핑": mark_of(manifest),
        "기대시각": expected,
        "가림결과": masked,
        "행": {n: {"fixed": mark_of(list(r["fixed"])), "text": mark_of(list(r["text"]))} for n, r in rows.items()},
    }
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    baseline_path(target).write_text(json.dumps(saved), encoding="utf-8")
    print(f"[기준값] {target}: {len(rows)}행, 시각 예정 {len(expected)}행, 가림 예정 {len(masked)}행")


def column_shape(cursor) -> list[tuple]:
    cursor.execute("SHOW COLUMNS FROM `개발_기록` LIKE '기록시각%'")
    return [(name, kind.lower(), null) for name, kind, null, *_ in cursor.fetchall()]


SHAPE = [("기록시각", "timestamp(6)", "YES"), ("기록시각_근거", "varchar(100)", "YES")]


def verify(target: str, stage: str | None, settings: dict, cursor, mask) -> int:
    """적용 결과를 적용 전 기준값과 대조한다. 어긋나면 1.

    본문(요약·상세·참조)은 행마다 셋 중 하나로 나눈다: 원본 그대로 / 예정한 결과대로 가림 / 그 밖의 변경(훼손 의심).
    가림 상태는 저절로 판별한다. 일부만 가려졌거나 그 밖의 변경이 하나라도 있으면 미완료다.
    stage 를 주면 그 상태(time: 가림 전·복구 뒤, mask: 가림 적용)인지까지 요구한다.
    """
    saved = json.loads(baseline_path(target).read_text(encoding="utf-8"))
    if saved["대상"] != target_id(settings):
        raise Abort("기준값을 만든 DB 와 지금 대상이 다릅니다")
    if saved["매핑"] != mark_of(load_manifest()):
        raise Abort("일지_기록시각.json 이 기준값을 만든 뒤 바뀌었습니다")
    shape = column_shape(cursor) == SHAPE
    _, rows = read_rows(cursor)
    expected, masked, before = saved["기대시각"], saved["가림결과"], saved["행"]
    missing = sum(n not in rows for n in before)
    added = sum(n not in before for n in rows)  # 기준값에 없는 행은 검사하지 못했으므로 통과시키지 않는다
    changed = sum(n in rows and mark_of(list(rows[n]["fixed"])) != old["fixed"] for n, old in before.items())
    kept = hidden = damaged = 0
    for n, old in before.items():
        if n not in rows:
            continue
        now = mark_of(list(rows[n]["text"]))
        if now == old["text"]:
            kept += 1
        elif now == masked.get(n):
            hidden += 1
        else:
            damaged += 1
    state = "time" if not hidden else "mask" if hidden == len(masked) else "일부만 가림"
    risky = sum(bool(cloud_risks(mask, *r["text"])) for r in rows.values()) if state == "mask" else 0
    filled = sum(r["when"] is not None for r in rows.values())
    wrong = sum((str(r["when"]) if r["when"] else None) != expected.get(n) for n, r in rows.items())
    bad_source = sum(r["source"] != (SOURCE if n in expected else None) for n, r in rows.items())
    names = {"time": "가림 없음(원본)", "mask": "가림 적용", "일부만 가림": "일부만 가림"}
    print(f"[대조] {target}: 열 형식 {'일치' if shape else '불일치'}, 전체 {len(rows)}, 채움 {filled}/{len(expected)}, "
          f"값 불일치 {wrong}, 근거 불일치 {bad_source}")
    print(f"        본문 상태: {names[state]} (원본 그대로 {kept}, 예정대로 가림 {hidden}/{len(masked)}, 그 밖의 변경 {damaged})")
    print(f"        추가된 행 {added}, 사라진 행 {missing}, 원본ID·발생시각 등 변경 {changed}, 가림 뒤 검사에 걸리는 행 {risky}")
    wrong_state = state == "일부만 가림" or (stage is not None and state != stage)
    ok = shape and not (added or missing or changed or damaged or risky or wrong or bad_source or wrong_state)
    print(f"        판정: {'확인' if ok else '미완료'}")
    return 0 if ok else 1


def sql_statements(text: str) -> list[str]:
    lines = [line for line in text.splitlines() if not line.startswith("--")]
    return [part.strip() for part in "\n".join(lines).split(";") if part.strip()]


def rehearse(mask) -> None:
    """클라우드 행의 사본을 실제 스키마(db/100)의 일회용 서버에 넣고, 실제 명령 경로(--apply 포함)를 그대로 돌린다.

    실제 DB 는 읽기만 한다. 사본·백업·기준값은 임시 폴더와 함께 지운다.
    """
    with open_target("cloud") as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT `번호`,`원본_ID`,`발생시각`,`행위자`,`기록_종류`,`요약`,`상세`,`참조` FROM `개발_기록` ORDER BY `번호`"
        )
        rows = list(cursor.fetchall())
    # 실제 행은 이미 가려졌을 수 있어, 가림 경로를 시험할 가짜 위험 행을 사본에만 더한다
    last = max((r[0] for r in rows), default=0)
    rows += [
        (last + i, f"rehearsal:{i}", rows[0][2], "시험", "test", "가짜 위험 행", detail, "docs/x.md")
        for i, detail in enumerate((r"경로 Q:\sample\file.txt 참고", "접속 포트 3307 확인"), 1)
    ]
    creates = [s for s in statements("100_ahrl_dev.sql") if s.startswith(("CREATE TABLE `개발_대화`", "CREATE TABLE `개발_기록`"))]
    # db/100 에는 새 열이 이미 있다. 업그레이드 경로를 시험하려면 '적용 전' 표를 만들어야 하므로 두 열 정의를 뺀다
    creates = [
        "\n".join(line for line in s.splitlines() if not line.lstrip().startswith("`기록시각")) for s in creates
    ]
    with (
        throwaway_server(init_command="SET time_zone='+00:00'") as (server, port),
        tempfile.TemporaryDirectory(prefix="ahrl_fix_") as work,
    ):
        with server.cursor() as cursor:
            cursor.execute("CREATE DATABASE t CHARACTER SET utf8mb4")
            cursor.execute("USE t")
            for statement in creates:
                cursor.execute(statement)
            cursor.executemany(
                "INSERT INTO `개발_기록` (`번호`,`원본_ID`,`발생시각`,`행위자`,`기록_종류`,`요약`,`상세`,`참조`) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                rows,
            )
            app_password = secrets.token_urlsafe(24)
            cursor.execute("CREATE USER 'app'@'127.0.0.1' IDENTIFIED BY %s", (app_password,))
            cursor.execute("GRANT SELECT, INSERT ON t.* TO 'app'@'127.0.0.1'")
        server.commit()
        settings = {"host": "127.0.0.1", "port": port, "database": "t", "user": "app", "password": app_password,
                    "tls_mode": "disabled", "ssl_ca": ""}
        module = sys.modules[__name__]
        with (
            patch.object(module, "load_settings", lambda *_, **__: dict(settings)),
            patch.object(module, "BACKUP_DIR", Path(work)),
            patch("builtins.input", lambda prompt="": "t" if "DB 이름" in prompt else "root"),
            patch("getpass.getpass", lambda *_: ""),
        ):
            run_cli = lambda *extra: main(["--target", "cloud", *extra])

            def apply(step: str, *extra) -> int:
                output = io.StringIO()
                with redirect_stdout(output):
                    run_cli("--step", step, *extra)
                plan = re.search(r"--plan ([0-9a-f]{16})", output.getvalue()).group(1)
                return run_cli("--step", step, "--apply", "--plan", plan, *extra)

            results = [run_cli("--baseline"), apply("column"), apply("time"), run_cli("--verify")]
            with server.cursor() as cursor:  # DBeaver 용 조회문도 적용된 사본에서 그대로 돌려 본다
                counts = []
                for statement in sql_statements(DBEAVER_SQL.read_text(encoding="utf-8")):
                    cursor.execute(statement)
                    counts.append(cursor.fetchall())
            server.commit()
            print(f"[사본] DBeaver 조회문: 열 {len(counts[1])}개, (전체, 채움, 빈칸) {tuple(map(int, counts[2][0]))}, 행 {len(counts[3])}")
            results.append(run_cli("--step", "time", "--apply", "--plan", "0" * 16))  # 다른 계획은 거절되어야 한다
            results += [apply("mask"), run_cli("--verify", "--stage", "mask")]
            results.append(run_cli("--verify", "--stage", "time"))  # 가림 뒤에 '원본 상태'를 요구하면 실패해야 한다
            results += [run_cli("--verify"), run_cli("--step", "mask", "--verify")]  # 저절로 판별·--step 지정
            with server.cursor() as cursor:  # 가림 외의 본문 변경은 훼손으로 잡혀야 한다
                cursor.execute("SELECT `번호`,`상세` FROM `개발_기록` ORDER BY `번호` LIMIT 1")
                number, detail = cursor.fetchone()
                cursor.execute("UPDATE `개발_기록` SET `상세`=%s WHERE `번호`=%s", (f"{detail}!", number))
            server.commit()
            results.append(run_cli("--verify"))
            with server.cursor() as cursor:
                cursor.execute("UPDATE `개발_기록` SET `상세`=%s WHERE `번호`=%s", (detail, number))
            server.commit()
            backup = str(next(Path(work).glob("mask_backup_*.json")))
            results += [apply("restore", "--backup", backup), run_cli("--verify")]
            with server.cursor() as cursor:  # 원본 ID 가 바뀐 행은 대조에서 잡혀야 한다
                cursor.execute("UPDATE `개발_기록` SET `원본_ID`=CONCAT(`원본_ID`,'x') ORDER BY `번호` LIMIT 1")
            server.commit()
            results.append(run_cli("--verify"))
            with server.cursor() as cursor:  # 되돌린 뒤, 기준값에 없는 행이 생기면 실패해야 한다
                cursor.execute("UPDATE `개발_기록` SET `원본_ID`=LEFT(`원본_ID`, CHAR_LENGTH(`원본_ID`)-1) ORDER BY `번호` LIMIT 1")
                cursor.execute("INSERT INTO `개발_기록` (`행위자`,`기록_종류`,`요약`) VALUES ('t','test','extra')")
            server.commit()
            results.append(run_cli("--verify"))
        denied = 0
        with connect_settings(settings) as app, app.cursor() as cursor:
            for statement in ("UPDATE `개발_기록` SET `요약`='x'", "ALTER TABLE `개발_기록` ADD COLUMN x INT"):
                try:
                    cursor.execute(statement)
                except pymysql.MySQLError as error:
                    denied += error.args[0] in (1044, 1142, 1143)  # 권한 거부만 센다
        print(f"[사본] 앱 계정의 UPDATE·ALTER 거절 {denied}/2")
    ok = results == [0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 1] and denied == 2
    print(f"[사본] 명령 경로 결과 {results} -> {'통과' if ok else '실패'}")
    if not ok:
        raise Abort("사본 시험이 기대와 다릅니다")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="개발_기록 보정(기본은 미리 보기)")
    parser.add_argument("--write-manifest", action="store_true")
    parser.add_argument("--rehearse", action="store_true")
    parser.add_argument("--baseline", action="store_true", help="적용 전 기준값 저장(읽기만)")
    parser.add_argument("--verify", action="store_true", help="적용 결과 대조(읽기만)")
    parser.add_argument("--stage", choices=["time", "mask"], help="--verify 에서 요구할 상태(없으면 저절로 판별)")
    parser.add_argument("--target", choices=TEAM)
    parser.add_argument("--step", choices=["column", "time", "mask", "restore"])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--plan", help="--apply 에 필수: 미리 보기가 알려 준 계획 지문")
    parser.add_argument("--backup")
    args = parser.parse_args(argv)
    reading = args.baseline or args.verify
    if not (args.write_manifest or args.rehearse or (args.target and (args.step or reading))):
        parser.error("--target 과 --step(또는 --baseline, --verify) 이 필요합니다")
    try:
        run(args)
    except Abort as error:
        print(f"중단: {error}")
        return 1
    except pymysql.MySQLError as error:
        print(f"실패: {type(error).__name__} (코드 {error.args[0] if error.args else '-'})")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
