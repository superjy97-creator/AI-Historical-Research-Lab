"""scripts/collect_dev.py 오프라인 시험. 가짜 Orca SQLite·가짜 값만 쓰고 실제 DB·대화 원문은 쓰지 않는다."""

import json
import os
import re
import sqlite3
from datetime import datetime, timedelta

import pymysql
import pytest

from scripts import collect_dev as cd

NOW = datetime(2026, 12, 13, 12, 0, 0)
MS = int((NOW - timedelta(hours=1) - datetime(1970, 1, 1)).total_seconds() * 1000)
CLAUDE, CODEX, AG, OUT = "11111111-aaaa", "22222222-bbbb", "33333333-cccc", "99999999-dddd"
FAKE_HOST = "fake-db-123.layerbase.example"
FAKE_PASSWORD = "fake-password-long-123"  # noqa: S105 (시험용 가짜 값)
FAKE_ENV = {
    "CLOUD_DEV_DB_HOST": FAKE_HOST,
    "CLOUD_DEV_DB_PORT": "41234",
    "CLOUD_DEV_DB_PASSWORD": FAKE_PASSWORD,
    "DEV_DB_HOST": "127.0.0.1",
    "DEV_DB_PORT": "3307",
    "DEV_DB_PASSWORD": "1234",
    "ANTHROPIC_API_KEY": "fake-anthropic-key-0000000000",
}


def mask():
    return cd.Masker(FAKE_ENV)


def make_orca(tmp_path, items, mails):
    chat = sqlite3.connect(tmp_path / "agent-session-domain.db")
    chat.execute("CREATE TABLE agent_session_records (session_id TEXT PRIMARY KEY, record_json TEXT)")
    chat.execute(
        "CREATE TABLE journal_items (session_id TEXT, epoch TEXT, item_id TEXT, ordinal INTEGER, kind TEXT,"
        " message_role TEXT, hidden INTEGER DEFAULT 0, turn_item_id TEXT, lifecycle_state TEXT, payload_json TEXT,"
        " opener_item_id TEXT)"
    )
    project = {"workspaceId": f"wid::{cd.ROOT}"}
    sessions = ((CLAUDE, "claude", project), (CODEX, "codex", project), (AG, "antigravity", project),
                ("x", "other", project), (OUT, "claude", {"workspaceId": "wid::C:/다른/폴더"}))
    for sid, provider, location in sessions:
        record = {"provider": provider, "createdAt": MS - 1000, "conversationName": None, "location": location}
        chat.execute("INSERT INTO agent_session_records VALUES (?,?)", (sid, json.dumps(record)))
    for row in items:
        chat.execute(
            "INSERT INTO journal_items (session_id, epoch, item_id, ordinal, kind, message_role, turn_item_id,"
            " lifecycle_state, payload_json, opener_item_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
            row if len(row) == 10 else (*row, None),
        )
    chat.execute(
        "CREATE TABLE journal_submission_attempts (session_id TEXT, item_id TEXT, dispatch_state TEXT, accepted_sequence INTEGER)"
    )
    chat.execute("INSERT INTO journal_submission_attempts VALUES (?,?,?,?)", (CLAUDE, "i12", "accepted", 5))
    chat.execute("INSERT INTO journal_submission_attempts VALUES (?,?,?,?)", (CLAUDE, "i13", "pending", None))
    chat.commit()
    chat.close()
    mail = sqlite3.connect(tmp_path / "orchestration.db")
    mail.execute(
        "CREATE TABLE messages (id TEXT, from_handle TEXT, to_handle TEXT, subject TEXT, body TEXT, type TEXT,"
        " created_at TEXT, sequence INTEGER)"
    )
    mail.executemany("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?)", mails)
    mail.commit()
    mail.close()


def msg(sid, item, ordinal, role, text, turn="t1", observed=MS, delivered=None):
    body = {"kind": "message", "role": role, "blocks": [{"type": "text", "text": text}]}
    if delivered:
        body["from"] = {"kind": "agent", "orchestration": {"messages": [{"messageId": m} for m in delivered]}}
    payload = {"body": body, "observedAt": observed}
    return (sid, "e1", item, ordinal, "message", role, turn, None, json.dumps(payload))


def turn(sid, item, state):
    return (sid, "e1", item, 0, "turn", None, None, state, "{}")


def opener(sid, item, state, opened):
    # 사용자 메시지(opened)가 연 턴
    return (sid, "e1", item, 0, "turn", None, None, state, "{}", opened)


@pytest.fixture
def orca(tmp_path):
    items = [
        turn(CLAUDE, "t1", "completed"),
        turn(CLAUDE, "t2", "running"),
        msg(CLAUDE, "i1", 1, "user", "질문입니다"),
        msg(CLAUDE, "i2", 2, "assistant", f"답변 {FAKE_PASSWORD} 포함"),
        msg(CLAUDE, "i3", 3, "assistant", "작성 중", turn="t2"),  # 진행 중 턴: 아직 수집 안 함
        msg(CLAUDE, "i4", 4, "user", "메일 전달본", delivered=["msg_known"]),  # 원본 있음: 제외
        msg(CLAUDE, "i5", 5, "user", "원본 없는 전달본", delivered=["msg_missing"]),  # 원본 없음: 보관
        msg(CLAUDE, "i6", 6, "user", "시각 없음", observed=None),
        msg(CLAUDE, "i7", 7, "user", "턴 정보 없음", turn=None),  # 완료 확인 불가: 보류
        msg(CLAUDE, "i11", 11, "user", "턴을 연 질문", turn=None),  # 턴을 열었으므로 제출 완료
        opener(CLAUDE, "t4", "running", "i11"),
        msg(CLAUDE, "i12", 12, "user", "진행 중 덧붙인 질문", turn=None),  # 제출 수락: 수집
        msg(CLAUDE, "i13", 13, "user", "아직 대기", turn=None),  # 수락 전: 보류
        msg(CLAUDE, "legacy:codex:x", 14, "assistant", "가져온 지난 대화", turn=None),  # 가져온 기록: 수집
        turn(CLAUDE, "t3", "interrupted"),
        msg(CLAUDE, "i10", 10, "assistant", "중단된 턴", turn="t3"),  # 중단: 본문 불변 미보장, 보류
        msg("x", "i8", 1, "user", "다른 도구 세션"),
        msg(OUT, "i9", 1, "user", "다른 프로젝트 세션"),
    ]
    mails = [
        ("msg_known", f"orca_session_id:{CLAUDE}", f"orca_session_id:{CODEX}", "제목", "본문", "question", "2026-12-13 01:00:00", 10),
        ("msg_term", "term_abcdef12", f"orca_session_id:{AG}", "작업", "완료", "status", "2026-12-13 02:00:00", 11),
        ("msg_none", "term_a", "term_b", "x", "y", "status", "2026-12-13 03:00:00", 12),
        ("msg_out", f"orca_session_id:{OUT}", f"orca_session_id:{CLAUDE}", "밖", "본문", "status", "2026-12-13 04:00:00", 13),
        ("msg_bad_time", f"orca_session_id:{CLAUDE}", f"orca_session_id:{CODEX}", "x", "y", "status", "잘못된 시각", 14),
    ]
    make_orca(tmp_path, items, mails)
    return tmp_path


def collect(orca_dir):
    batch = cd.Batch()
    cd.collect_orca(batch, mask(), NOW, orca_dir / "agent-session-domain.db", orca_dir / "orchestration.db")
    return batch


# ---------- 수집 ----------
def test_완료된_턴의_메시지만_수집하고_전달본은_저장하지_않음(orca):
    batch = collect(orca)
    chat = {m.origin: m for m in batch.messages if m.origin.startswith("orca:")}
    assert set(chat) == {f"orca:{CLAUDE}/{i}" for i in ("i1", "i2", "i11", "i12", "legacy:codex:x")}
    assert batch.held["전달 메일의 원본 미확인 보류"] == 1  # i5: 원본이 나중에 올 수 있어 보류
    assert batch.held["완료 확인 안 된 메시지 보류"] == 3  # i7 턴 없음, i10 중단, i13 수락 전
    assert batch.held["메시지 시각 없음"] == 1
    assert chat[f"orca:{CLAUDE}/i1"].occurred == NOW - timedelta(hours=1)
    assert "x" not in batch.conversations  # Orca 세 에이전트 외 세션은 제외
    assert OUT not in batch.conversations and batch.held["프로젝트 밖 세션 제외"] == 1


def test_메일은_받는_쪽_메일함에_실제_보낸이로_저장(orca):
    batch = collect(orca)
    mails = {m.origin: m for m in batch.messages if m.origin.startswith("orca-mail:")}
    assert set(mails) == {"orca-mail:msg_known", "orca-mail:msg_term"}
    known = mails["orca-mail:msg_known"]
    assert (known.conv_key, known.sender, known.receiver, known.seq) == (f"mail-in:{CODEX}", "claude", "codex", 10)
    assert mails["orca-mail:msg_term"].sender == "term_abcdef12"  # 작성자를 바꾸지 않는다
    assert batch.conversations[f"mail-in:{AG}"].agent == "antigravity"
    assert batch.held["메일 주인 에이전트 미확인"] == 1
    assert batch.held["프로젝트 밖 세션과의 메일 보류"] == 1
    assert batch.held["메일 시각 없음"] == 1


def test_저장되지_않는_메일을_가리키는_전달본은_보류(tmp_path):
    # 원본 메일이 보류되면(시각 오류) 그 메일을 가리키는 채팅 전달본도 제외 근거가 없으므로 보류로 집계한다
    items = [turn(CLAUDE, "t1", "completed"), msg(CLAUDE, "i1", 1, "user", "전달본", delivered=["msg_bad"])]
    mails = [("msg_bad", f"orca_session_id:{CODEX}", f"orca_session_id:{CLAUDE}", "x", "y", "status", "잘못", 1)]
    make_orca(tmp_path, items, mails)
    batch = collect(tmp_path)
    assert batch.messages == [] and batch.held["전달 메일의 원본 미확인 보류"] == 1


def test_저장_전_비밀값_가림(orca):
    batch = collect(orca)
    text = next(m.content for m in batch.messages if m.origin.endswith("/i2"))
    assert FAKE_PASSWORD not in text and "[가림]" in text


def test_원본_ID가_길면_자르지_않고_보류(orca):
    batch = cd.Batch()
    assert not cd.origin_ok(batch, "x" * (cd.ID_MAX + 1))
    assert batch.held == {"원본 ID가 너무 김": 1}


# ---------- 마스킹 ----------
def test_마스킹_알려진_값과_패턴():
    m = mask()
    text = m(
        f"접속 {FAKE_HOST}:41234 / PORT=41234 / 포트 41234 / 숫자 41234 그대로\n"
        "DB_PASSWORD=abc\nkey sk-abcdefghijklmnopqrstu\n해시 *0123456789ABCDEF0123456789ABCDEF01234567\n"
        "other.layerbase.dev 주소, 로컬 1234 는 짧아서 그대로\n"
        "Authorization: Bearer abcdefghijklmnop1234 / mysql://user:secretpw@db.example/x\nAUTH_TOKEN_PEPPER=zzz"
    )
    assert "abcdefghijklmnop1234" not in text and "secretpw" not in text and "zzz" not in text
    assert FAKE_HOST not in text and "other.layerbase.dev" not in text
    assert "PORT=[가림:포트]" in text and "포트 [가림:포트]" in text and "숫자 41234 그대로" in text
    assert "DB_PASSWORD=[가림]" in text and "sk-abc" not in text and "0123456789ABCDEF0123" not in text
    assert "로컬 [가림]" in text  # 12/14: 4자리 로컬 비밀번호도 경계가 있으면 가린다


def test_클라우드_주소를_모르면_저장_거절(monkeypatch):
    monkeypatch.setattr(cd, "read_env", lambda: {"DEV_DB_HOST": "127.0.0.1"})
    with pytest.raises(cd.DbConfigError):
        cd.make_masker()


# ---------- 개발일지 ----------
LOG = """# 제목
## 결정
내용 A
```text
## 코드 안의 제목
```
## 결정
내용 B
## 다른 절
내용 C
"""


def test_절_나누기_코드블록과_같은_제목():
    sections = cd.split_sections(LOG)
    assert [h for h, _ in sections] == ["결정", "결정", "다른 절"]
    assert "## 코드 안의 제목" in sections[0][1]


def write_log(tmp_path, text, age_minutes=30):
    path = tmp_path / "개발일지_2026-12-13.md"
    path.write_text(text, encoding="utf-8")
    old = (NOW - timedelta(minutes=age_minutes) - datetime(1970, 1, 1)).total_seconds()
    os.utime(path, (old, old))
    return path


def test_일지_ID는_순서가_바뀌어도_같고_내용이_바뀌면_새_행(tmp_path):
    write_log(tmp_path, LOG)
    first = cd.Batch()
    cd.collect_records(first, mask(), NOW, tmp_path)
    reordered = "# 제목\n## 다른 절\n내용 C\n" + LOG.split("# 제목\n", 1)[1].replace("## 다른 절\n내용 C\n", "")
    write_log(tmp_path, reordered)
    second = cd.Batch()
    cd.collect_records(second, mask(), NOW, tmp_path)
    assert {r.origin for r in first.records} == {r.origin for r in second.records}
    write_log(tmp_path, LOG.replace("내용 C", "내용 C 정정"))
    third = cd.Batch()
    cd.collect_records(third, mask(), NOW, tmp_path)
    assert len({r.origin for r in third.records} - {r.origin for r in first.records}) == 1
    assert all("결정" not in r.origin and "내용" not in r.origin for r in first.records)  # ID 에 원문 없음
    record = first.records[0]
    assert record.occurred == datetime(2026, 12, 12, 15, 0) and "대표값" in record.detail


def test_편집_중인_일지는_보류(tmp_path):
    write_log(tmp_path, LOG, age_minutes=1)
    batch = cd.Batch()
    cd.collect_records(batch, mask(), NOW, tmp_path)
    assert batch.records == [] and batch.held


# ---------- 저장(SQLite 로 흉내 낸 DB: 같은 UNIQUE 제약, 중복은 1062 로 바꿔 전달) ----------
class SqliteCursor:
    def __init__(self, conn):
        self.cur = conn.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=()):
        sql = sql.replace("%s", "?").replace("SHA2(`상세`, 256)", "SHA2(`상세`)")
        if sql.startswith("SHOW COLUMNS"):
            sql = "SELECT name FROM pragma_table_info('개발_기록') WHERE name LIKE '기록시각%'"
        try:
            self.cur.execute(sql, tuple(params or ()))
        except sqlite3.IntegrityError as error:
            raise pymysql.err.IntegrityError(1062, str(error)) from None

    def fetchall(self):
        return self.cur.fetchall()

    def fetchone(self):
        return self.cur.fetchone()


class SqliteConn:
    def __init__(self):
        self.conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
        self.conn.create_function("SHA2", 1, cd.content_hash)
        self.conn.executescript(
            """
            CREATE TABLE `개발_대화` (`번호` INTEGER PRIMARY KEY AUTOINCREMENT, `오르카_세션번호` TEXT UNIQUE,
              `에이전트` TEXT, `제목` TEXT, `시작시각` timestamp);
            CREATE TABLE `개발_메시지` (`번호` INTEGER PRIMARY KEY AUTOINCREMENT, `대화_번호` INTEGER, `순번` INTEGER,
              `역할` TEXT, `보낸이` TEXT, `받는이` TEXT, `내용` TEXT, `내용_해시` TEXT, `원본_ID` TEXT UNIQUE,
              `발생시각` timestamp, UNIQUE(`대화_번호`, `순번`));
            CREATE TABLE `개발_기록` (`번호` INTEGER PRIMARY KEY AUTOINCREMENT, `발생시각` timestamp, `행위자` TEXT,
              `기록_종류` TEXT, `요약` TEXT, `상세` TEXT, `참조` TEXT, `원본_ID` TEXT UNIQUE,
              `기록시각` timestamp, `기록시각_근거` TEXT);
            """
        )
        self.commits = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return SqliteCursor(self.conn)

    def commit(self):
        self.commits += 1


WHEN = datetime(2026, 12, 13, 1, 2, 3, 456000)
DEMO_ALIAS_KEY = "test-alias-key-" * 3


def sample_batch():
    batch = cd.Batch()
    batch.conversations["s1"] = cd.Conversation("s1", "claude", "대화", WHEN)
    batch.messages = [cd.Message("s1", i, "user", "user", "claude", f"본문 {i}", f"orca:s1/{i}", WHEN) for i in (1, 2)]
    batch.records = [cd.Record("devlog:x#a~1@b", WHEN, "개발팀", "decision", "요약", "상세", "docs/x")]
    return batch


def test_저장은_멱등이고_원본_시각을_보존():
    db = SqliteConn()
    first = cd.sync(db, sample_batch())
    second = cd.sync(db, sample_batch())
    assert (first.conversations, first.messages, first.records, first.clean) == (1, 2, 1, True)
    assert (second.inserted, second.already, second.clean) == (0, 3, True)
    assert db.conn.execute("SELECT `발생시각` FROM `개발_메시지` WHERE `원본_ID`='orca:s1/1'").fetchone()[0] == WHEN


def test_같은_원본_ID의_내용이_바뀌면_충돌로_집계하고_확정하지_않음():
    db = SqliteConn()
    cd.sync(db, sample_batch())
    changed = sample_batch()
    changed.messages[0].content = "몰래 바뀐 본문"
    changed.records[0].detail = "바뀐 상세"
    result = cd.sync(db, changed)
    assert result.conflicts == 2 and "orca:s1/1" not in result.ok and not result.clean


def test_다른_ID가_같은_순번이면_충돌():
    db = SqliteConn()
    cd.sync(db, sample_batch())
    batch = sample_batch()
    batch.messages.append(cd.Message("s1", 1, "user", "user", "claude", "다른 것", "orca:s1/other", WHEN))
    result = cd.sync(db, batch)
    assert result.conflicts == 1 and "orca:s1/other" not in result.ok


def test_대화가_없는_메시지는_매핑_실패():
    batch = sample_batch()
    batch.messages.append(cd.Message("없는대화", 1, "user", "user", "claude", "x", "orca:none/1", WHEN))
    result = cd.sync(SqliteConn(), batch)
    assert result.unmapped == 1 and not result.clean


def wire(monkeypatch, tmp_path, local, cloud, batches, cloud_fails=()):
    """run_once 가 가짜 로컬·클라우드 DB를 쓰게 한다. cloud_fails 의 회차에는 클라우드 접속이 실패한다."""
    calls = {"cloud": 0}
    feed = iter(batches)

    def open_target(target):
        if target == "cloud":
            calls["cloud"] += 1
            if calls["cloud"] in cloud_fails:
                raise pymysql.err.OperationalError(2003, "가짜 접속 실패")
            return cloud
        return local

    monkeypatch.setattr(cd, "gather", lambda mask: next(feed))
    monkeypatch.setattr(cd, "make_masker", lambda **_: cd.Masker({cd.CLOUD_ID_KEY: DEMO_ALIAS_KEY}))
    monkeypatch.setattr(cd, "_local_identities", set)
    monkeypatch.setattr(cd, "open_target", open_target)
    monkeypatch.setattr(cd, "BUNDLE_PATH", tmp_path / "bundle.json")
    target = {"host": "cloud.invalid", "port": 3306, "database": "t"}
    monkeypatch.setattr(cd, "load_settings", lambda team, **_: dict(target))
    monkeypatch.setattr(cd, "connect_settings", lambda settings: open_target("cloud"))


def review(capsys) -> str:
    """전송 미리 보기를 하고 검토 지문을 돌려준다."""
    capsys.readouterr()
    assert cd.main(["--dry-run", "--cloud"]) == 0
    return re.search(r"--reviewed ([0-9a-f]{16})", capsys.readouterr().out).group(1)


def send(fingerprint: str) -> int:
    return cd.main(["--once", "--cloud", "--reviewed", fingerprint])


def cloud_ids(cloud):
    return {row[0] for row in cloud.conn.execute("SELECT `원본_ID` FROM `개발_메시지`")}


def test_클라우드_실패_뒤_원본이_사라져도_로컬_확정분을_다음에_보냄(monkeypatch, tmp_path, capsys):
    local, cloud = SqliteConn(), SqliteConn()
    wire(monkeypatch, tmp_path, local, cloud, [sample_batch(), cd.Batch()], cloud_fails={1})
    assert cd.main(["--once"]) == 0  # 로컬 확정
    fingerprint = review(capsys)
    assert send(fingerprint) == 1  # 1회차: 클라우드 실패
    assert cloud_ids(cloud) == set()
    assert send(fingerprint) == 0  # 2회차: 같은 검토 묶음을 로컬 DB에서 다시 보냄
    ids = cloud_ids(cloud)
    assert len(ids) == 2 and all(len(value) == 64 and "orca:" not in value for value in ids)


def test_로컬_충돌분은_클라우드로_가지_않음(monkeypatch, tmp_path, capsys):
    local, cloud = SqliteConn(), SqliteConn()
    cd.sync(local, sample_batch())
    changed = sample_batch()
    changed.messages[0].content = "원본에서 바뀐 본문"
    wire(monkeypatch, tmp_path, local, cloud, [changed])
    assert cd.main(["--once"]) == 1  # 로컬 충돌 보고
    assert send(review(capsys)) == 0
    # 클라우드에는 로컬에 확정된 원래 본문이 간다(바뀐 본문은 어디에도 저장되지 않음)
    assert cloud.conn.execute("SELECT `내용` FROM `개발_메시지` WHERE `순번`=1").fetchone()[0] == "본문 1"


def test_검토_뒤_묶음이_달라지면_클라우드에_접속하지_않음(monkeypatch, tmp_path, capsys):
    local, cloud = SqliteConn(), SqliteConn()
    later = sample_batch()
    later.messages[0].seq, later.messages[0].origin, later.messages[0].content = 9, "orca:s1/9", "검토 뒤 생긴 본문"
    wire(monkeypatch, tmp_path, local, cloud, [sample_batch(), later])
    assert cd.main(["--once"]) == 0
    fingerprint = review(capsys)
    assert cd.main(["--once"]) == 0  # 검토 뒤 로컬에 새 행이 늘어남
    assert send(fingerprint) == 1
    assert cloud_ids(cloud) == set() and cloud.commits == 0


def test_검토_뒤_전송_대상이_바뀌면_보내지_않음(monkeypatch, tmp_path, capsys):
    local, cloud = SqliteConn(), SqliteConn()
    wire(monkeypatch, tmp_path, local, cloud, [sample_batch()])
    assert cd.main(["--once"]) == 0
    fingerprint = review(capsys)
    monkeypatch.setattr(cd, "load_settings", lambda team, **_: {"host": "other.invalid", "port": 3306, "database": "t"})
    assert send(fingerprint) == 1 and cloud.commits == 0


def test_검토_지문_없이는_클라우드로_보내지_않음(monkeypatch, tmp_path):
    local, cloud = SqliteConn(), SqliteConn()
    wire(monkeypatch, tmp_path, local, cloud, [sample_batch()])
    assert cd.main(["--once", "--cloud"]) == 1
    assert local.commits == 0 and cloud.commits == 0


def test_대화_메타데이터가_다르면_충돌이고_메시지를_붙이지_않음():
    db = SqliteConn()
    cd.sync(db, sample_batch())
    other = sample_batch()
    other.conversations["s1"] = cd.Conversation("s1", "codex", "대화", WHEN)
    other.messages.append(cd.Message("s1", 3, "user", "user", "codex", "새 것", "orca:s1/3", WHEN))
    result = cd.sync(db, other)
    assert result.conflicts == 1 and "orca:s1/3" not in result.ok


def test_묶음_안_같은_ID_다른_값은_충돌():
    batch = sample_batch()
    batch.messages.append(cd.Message("s1", 1, "user", "user", "claude", "다른 값", "orca:s1/1", WHEN))
    result = cd.sync(SqliteConn(), batch)
    assert result.conflicts == 1 and "orca:s1/1" not in result.ok


def test_미리보기는_DB에_쓰지_않고_건수만_출력(orca, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cd, "read_env", lambda: FAKE_ENV)
    monkeypatch.setattr(cd, "orca_dir", lambda: orca)
    monkeypatch.setattr(cd, "RECORDS_DIR", tmp_path / "없음")
    monkeypatch.setattr(cd, "connect_settings", lambda *_: pytest.fail("DB 접속 금지"))
    assert cd.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "메시지" in out and FAKE_HOST not in out and FAKE_PASSWORD not in out and "질문" not in out


def test_짧은_비밀번호_이메일_사용자경로_가림():
    mask = cd.Masker({"DEV_DB_PASSWORD": "4821"})
    text = mask("접속값 4821, 번호 148210, a.b@example.com, C:\\Users\\Hong Gil\\x\\y.txt, /home/abc/z")
    assert "접속값 [가림]" in text and "148210" in text
    assert "example.com" not in text and "Hong" not in text and "abc" not in text
    assert mask("Co-Authored-By: <noreply@anthropic.com>").endswith("<noreply@anthropic.com>")


def test_전송_전_재검사는_의심_행을_보류():
    mask = cd.Masker({})
    when = datetime(2026, 12, 14)
    batch = cd.Batch()
    batch.conversations["k"] = cd.Conversation("k", "claude", "연구 계획", when)
    for number, content in enumerate(
        ["정상 글", "비밀번호는 1234 입니다", "x@y.co 로 보내", "CREATE USER a IDENTIFIED BY 'z'"]
    ):
        batch.messages.append(cd.Message("k", number, "user", "user", "claude", content, f"o{number}", when))
    safe = cd.screen(batch, mask)
    assert [m.content for m in safe.messages] == ["정상 글"]
    assert sum(safe.held.values()) == 3


def test_records_only는_대화_원문을_클라우드에_보내지_않음(monkeypatch):
    when = datetime(2026, 12, 14)
    local = cd.Batch()
    local.conversations["k"] = cd.Conversation("k", "claude", "a@b.co", when)
    local.messages.append(cd.Message("k", 1, "user", "user", "claude", "원문", "orca:k/1", when))
    local.records.append(cd.Record("devlog:x", when, "개발팀", "decision", "요약", "상세", "docs/x.md"))
    sent = []
    monkeypatch.setattr(cd, "open_target", lambda target: __import__("contextlib").nullcontext())
    monkeypatch.setattr(cd, "load_local", lambda connection: local)
    monkeypatch.setattr(cd, "make_masker", lambda **_: cd.Masker({}))
    monkeypatch.setattr(cd, "_local_identities", set)
    local.records.append(cd.Record("devlog:old", when, "개발팀", "decision", "옛 판", "상세", "docs/x.md"))
    monkeypatch.setattr(cd, "collect_records", lambda batch, *_: batch.records.append(local.records[0]))
    monkeypatch.setattr(cd, "store", lambda target, batch, settings=None: sent.append(batch))
    monkeypatch.setattr(cd, "load_settings", lambda *_, **__: {})
    monkeypatch.setattr(cd, "fingerprint", lambda *_: "검토함")
    cd.push_cloud("검토함", records_only=True)
    assert not sent[0].messages and not sent[0].conversations and len(sent[0].records) == 1
    assert local.conversations["k"].title == "a@b.co"


@pytest.mark.parametrize(("table", "field", "candidate"), [
    ("conversation", "agent", "sample@example.org"),
    ("conversation", "key", "shared-user-path C:\\Work\\archive"),
    ("message", "role", "Sample Person"),
    ("message", "sender", "sample-db-user"),
    ("message", "receiver", "접속 포트 3307"),
    ("message", "content", "Orca 메시지 msg_a1b2c3d4e5f6"),
    ("message", "content", "mysql -p demo-inline"),
    ("message", "content", "docs%2F02_course%2Fprivate.md"),
    ("message", "content", r"예시Q:\Work\archive.txt"),
    ("message", "content", "예시Q%3A%2FWork%2Farchive.txt"),
    ("message", "origin", "orca:s1/\\\\sample-host\\share\\file"),
    ("record", "kind", "mysql://sample-db.local"),
    ("record", "actor", "Sample Person"),
    ("record", "ref", "docs/01_references/appendix/private.md"),
    ("record", "origin", "msg_a1b2c3d4e5f6"),
])
def test_출력_문자열_필드의_위험은_행별로_보류(table, field, candidate):
    mask = cd.Masker({"DEV_DB_USER": "sample-db-user"}, {"Sample Person"})
    batch = sample_batch()
    row = {"conversation": batch.conversations["s1"], "message": batch.messages[0], "record": batch.records[0]}[table]
    setattr(row, field, candidate)
    screened = cd.screen(batch, mask)
    if table == "conversation":
        assert not screened.conversations and not screened.messages
        assert screened.held == {"대화": 1, "메시지(상위 대화 보류 또는 없음)": 2}
    elif table == "message":
        assert len(screened.messages) == 1
        assert screened.held == {"메시지": 1}
    else:
        assert not screened.records
        assert screened.held == {"기록": 1}
    assert getattr(row, field) == candidate


def test_공개_HTTPS_URL은_드라이브_경로로_보류하지_않음():
    batch = sample_batch()
    batch.messages[0].content = "공개 자료 https://example.org/guide"

    assert cd.screen(batch, cd.Masker({})).messages == batch.messages


def test_가명은_같은_키로_재실행해도_조인과_중복_제거를_보존():
    batch = sample_batch()
    session = batch.conversations.pop("s1")
    session.key = "00000000-0000-4000-8000-000000000001"
    batch.conversations[session.key] = session
    for message in batch.messages:
        message.conv_key = session.key
        message.origin = f"orca:{session.key}/{message.seq}"
    safe = cd.screen(batch, cd.Masker({}))
    first = cd._with_cloud_aliases(safe, DEMO_ALIAS_KEY)
    second = cd._with_cloud_aliases(safe, DEMO_ALIAS_KEY)
    different = cd._with_cloud_aliases(safe, DEMO_ALIAS_KEY + "different")
    assert first == second and first != different
    [alias] = first.conversations
    assert len(alias) == 64 and all(m.conv_key == alias for m in first.messages)
    assert set(first.conversations).isdisjoint(batch.conversations)
    assert {m.origin for m in first.messages}.isdisjoint(m.origin for m in batch.messages)
    cloud = SqliteConn()
    assert cd.sync(cloud, first).inserted == 4
    assert cd.sync(cloud, second).inserted == 0
    assert len(cloud_ids(cloud)) == 2 and session.key in batch.conversations


def test_클라우드_미리보기는_로컬_확정분만_조회하며_업로드와_같이_보류(monkeypatch, tmp_path, capsys):
    local, cloud = SqliteConn(), SqliteConn()
    batch = sample_batch()
    batch.messages[0].content = "Sample Person"
    cd.sync(local, batch)
    wire(monkeypatch, tmp_path, local, cloud, [])
    monkeypatch.setattr(cd, "_local_identities", lambda: {"Sample Person"})
    monkeypatch.setattr(cd, "make_masker", lambda **kw: cd.Masker(
        {cd.CLOUD_ID_KEY: DEMO_ALIAS_KEY}, **kw,
    ))
    assert cd.main(["--dry-run", "--cloud"]) == 0
    text = capsys.readouterr().out
    reviewed = re.search(r"--reviewed ([0-9a-f]{16})", text).group(1)
    assert "메시지 1" in text and "보류: 메시지 1" in text
    assert cloud.commits == 0 and local.commits == 1
    assert "Sample Person" not in text
    assert cd.push_cloud(reviewed).messages == 1


def test_별도_가명_키가_없으면_대화가_있는_전송은_클라우드에_연결하지_않음(monkeypatch, tmp_path):
    local, cloud = SqliteConn(), SqliteConn()
    cd.sync(local, sample_batch())
    wire(monkeypatch, tmp_path, local, cloud, [])
    monkeypatch.setattr(cd, "make_masker", lambda **_: cd.Masker({}))
    with pytest.raises(cd.DbConfigError, match=cd.CLOUD_ID_KEY):
        cd.push_cloud("검토함")
    assert cloud.commits == 0


@pytest.mark.parametrize("extra", [["--watch", "--cloud"], ["--watch", "--cloud", "--records-only"]])
def test_자동_클라우드_전송은_차단(monkeypatch, tmp_path, capsys, extra):
    local, cloud = SqliteConn(), SqliteConn()
    wire(monkeypatch, tmp_path, local, cloud, [sample_batch()])
    assert cd.main(extra) == 1
    assert local.commits == 0 and cloud.commits == 0
    assert "차단" in capsys.readouterr().out


def test_watch_는_로컬에만_저장(monkeypatch, tmp_path):
    local, cloud = SqliteConn(), SqliteConn()
    wire(monkeypatch, tmp_path, local, cloud, [sample_batch()])
    cd.watch_step()
    assert local.commits == 1 and cloud.commits == 0


def test_검토_지문_없는_전송_함수는_없음():
    with pytest.raises(TypeError):
        cd.push_cloud()


def test_일지만_미리_보면_후속_명령에도_같은_옵션이_붙음(monkeypatch, tmp_path, capsys):
    local, cloud = SqliteConn(), SqliteConn()
    wire(monkeypatch, tmp_path, local, cloud, [])
    assert cd.main(["--dry-run", "--cloud", "--records-only"]) == 0
    assert "--once --cloud --records-only --reviewed " in capsys.readouterr().out


def test_기록시각은_확인된_절만_채우고_나머지는_비움(tmp_path):
    (tmp_path / "개발일지_2026-12-01.md").write_text(
        "## 확인된 절\n가\n## 모르는 절\n나\n## 겹친 절\n다\n## 겹친 절\n라\n", encoding="utf-8"
    )
    batch = cd.Batch()
    cd.collect_records(
        batch, cd.Masker({}), datetime(2030, 1, 1), tmp_path,
        lambda _, heading: WHEN if heading != "모르는 절" else None,
    )
    assert [(r.summary, r.recorded, r.recorded_source) for r in batch.records] == [
        ("확인된 절", WHEN, cd.RECORDED_SOURCE),
        ("모르는 절", None, None),
        ("겹친 절", None, None),
        ("겹친 절", None, None),
    ]


@pytest.mark.parametrize("has_columns", [True, False])
def test_기록시각은_새_행과_함께_저장하고_열이_없는_DB_에도_저장(has_columns):
    db = SqliteConn()
    if not has_columns:
        db.conn.execute("ALTER TABLE `개발_기록` DROP COLUMN `기록시각`")
        db.conn.execute("ALTER TABLE `개발_기록` DROP COLUMN `기록시각_근거`")
    record = cd.Record("devlog:x#a~1@b", WHEN, "개발팀", "decision", "요약", "상세", "docs/x", WHEN, cd.RECORDED_SOURCE)
    assert cd.sync(db, cd.Batch(records=[record])).records == 1
    stored = cd.load_local(db).records[0]
    assert (stored.recorded, stored.recorded_source) == ((WHEN, cd.RECORDED_SOURCE) if has_columns else (None, None))
    again = cd.sync(db, cd.Batch(records=[record]))
    assert (again.records, again.already, again.conflicts) == (0, 1, 0)


def test_Orca_원본이_없으면_기록시각을_지어내지_않음(tmp_path):
    assert cd.journal_evidence(tmp_path)("개발일지_2026-12-01.md", "절") is None


@pytest.mark.parametrize("tool, confirmed", [("Edit", True), ("PowerShell", True), ("Write", False)])
def test_첫_관측이_전체_쓰기면_기록시각을_비움(monkeypatch, tool, confirmed):
    from datetime import UTC

    from tools.verification import journal_times

    seen = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
    later = datetime(2026, 12, 1, 4, 0, tzinfo=UTC)
    writes = [(seen, tool, "개발일지_2026-12-01.md", "## 절"), (later, "Edit", "개발일지_2026-12-01.md", "## 절")]
    monkeypatch.setattr(journal_times, "tool_writes", lambda base=None: writes)
    found = cd.journal_evidence()("개발일지_2026-12-01.md", "절")
    assert found == (seen.replace(tzinfo=None) if confirmed else None)
