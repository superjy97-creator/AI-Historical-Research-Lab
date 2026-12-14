"""로컬 MariaDB 저장·조회·무결성·권한·사용자 격리 검증(DB 설계 v1.2). 모든 가상 데이터는 시험 끝에 롤백되어 남지 않는다."""

# [흐름] 접속 -> 가상 사용자·데이터 저장 -> 기대한 성공 또는 거절 확인 -> 롤백(저장 취소)
# [이유] 설계 문서의 규칙이 실제 DB에서 지켜지는지 자동으로 확인한다. 실제 역사 자료와 실제 토큰은 쓰지 않는다
import hashlib
import os
import re
import secrets
import uuid

import pymysql
import pytest

from backend.db import DbConfigError, connect
from scripts.setup_local_db import statements

# MariaDB 오류 번호
# DB가 거절할 때 돌려주는 번호: 중복, 연결 대상 없음, 조건 위반, 권한 없음
DUPLICATE = {1062}
FK_FAIL = {1452}
CHECK_FAIL = {4025}
DENIED = {1044, 1142, 1143, 1227, 1370}


# 설정이 없으면 실패가 아니라 건너뜀으로 표시한다
def _connect_or_skip(team):
    try:
        return connect(team)
    except DbConfigError as error:
        pytest.skip(str(error))


# 연구팀 계정 연결을 빌려주고 시험이 끝나면 저장을 모두 취소한다
@pytest.fixture()
def rdb():
    connection = _connect_or_skip("research")
    yield connection
    connection.rollback()
    connection.close()


# 개발팀 계정 연결
@pytest.fixture()
def ddb():
    connection = _connect_or_skip("dev")
    yield connection
    connection.rollback()
    connection.close()


# 겹치지 않는 무작위 식별값
def uid():
    return str(uuid.uuid4())


# 시험용 가짜 해시(64자리 16진수). 실제 토큰·pepper 와 무관하다
def fake_hash():
    return hashlib.sha256(secrets.token_bytes(16)).hexdigest()


def errno_of(error):
    return error.value.args[0]


# 가상 사용자 한 명을 만들고 번호를 돌려준다
def seed_user(conn):
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `연구_사용자` (`고유식별자`, `토큰_해시`, `복구코드_해시`, `토큰_발급시각`) "
        "VALUES (%s,%s,%s,UTC_TIMESTAMP(6))",
        (uid(), fake_hash(), fake_hash()),
    )
    return cur.lastrowid


# 사용자의 대화와 연구 실행을 만든다. 사용자를 주지 않으면 새로 만든다
def seed_run(conn, title="가상 연구실 대화", user=None, key=None):
    user = user or seed_user(conn)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `연구_대화` (`사용자_번호`, `고유식별자`, `제목`) VALUES (%s, %s, %s)",
        (user, uid(), title),
    )
    conv = cur.lastrowid
    cur.execute(
        "INSERT INTO `연구_실행` (`고유식별자`, `대화_번호`, `연구질문`, `중복방지_키`) VALUES (%s,%s,%s,%s)",
        (uid(), conv, "가상 질문: 예송논쟁의 쟁점은?", key or uid()[:30]),
    )
    return conv, cur.lastrowid


# 같은 대화 안에 실행을 하나 더 만든다
def add_run(conn, conv, key):
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `연구_실행` (`고유식별자`, `대화_번호`, `연구질문`, `중복방지_키`) VALUES (%s,%s,'q',%s)",
        (uid(), conv, key),
    )
    return cur.lastrowid


def user_of_conv(conn, conv):
    cur = conn.cursor()
    cur.execute("SELECT `사용자_번호` FROM `연구_대화` WHERE `번호`=%s", (conv,))
    return cur.fetchone()[0]


# 가상 공개 출처 하나를 만든다
def seed_source(conn, external_id=None):
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `연구_출처` (`제공처`, `외부_식별자`, `제목`, `출처_유형`) VALUES ('virtual',%s,'가상 사료','test')",
        (external_id or uid(),),
    )
    return cur.lastrowid


# 실행 안의 일반 기록 하나
def seed_event(conn, run_id, seq=1):
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`) VALUES (%s,%s,'agent_message','claude')",
        (run_id, seq),
    )
    return cur.lastrowid


# 지식 저장. 열 값을 바꿔 다른 사용자 자료와의 연결을 흉내 낸다
def insert_knowledge(
    conn, user, conv=None, run=None, source=None, evidence=None, verify="unverified"
):
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `연구_지식` (`사용자_번호`, `대화_번호`, `실행_번호`, `출처_번호`, `근거_기록_번호`, "
        "`지식_종류`, `주제`, `내용`, `검증_상태`) VALUES (%s,%s,%s,%s,%s,'finding','가상 주제','가상 내용',%s)",
        (user, conv, run, source, evidence, verify),
    )
    return cur.lastrowid


# AI가 사람에게 승인을 요청한 기록
def hitl_request(conn, run_id, seq=1, key="k1", stage="hitl1", version=0):
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`, `요청_식별자`, `대상_단계`, `대상_버전`) "
        "VALUES (%s,%s,'hitl_request','system',%s,%s,%s)",
        (run_id, seq, key, stage, version),
    )
    return cur.lastrowid


# 사람이 그 요청에 답한 기록. 인자를 바꿔 잘못된 승인을 흉내 낸다
def hitl_decision(conn, run_id, request_id, seq=2, key="k1", stage="hitl1", version=0):
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`, `요청_식별자`, `승인요청_번호`, "
        "`대상_단계`, `대상_버전`, `결정`, `승인자`) "
        "VALUES (%s,%s,'hitl_decision','human',%s,%s,%s,%s,'approved','user')",
        (run_id, seq, key, request_id, stage, version),
    )
    return cur.lastrowid


# ---------- 저장·조회 ----------
# 한글이 깨지지 않고 저장·조회되는지
def test_저장_조회_한글(rdb):
    conv, _ = seed_run(rdb, "한글 제목 확인")
    cur = rdb.cursor()
    cur.execute("SELECT `제목`, `생성시각` FROM `연구_대화` WHERE `번호`=%s", (conv,))
    title, created = cur.fetchone()
    assert title == "한글 제목 확인"
    assert created is not None


# JSON 부가정보 안의 값을 DB에서 꺼낼 수 있는지
def test_json_저장_조회(rdb):
    _, run = seed_run(rdb)
    cur = rdb.cursor()
    cur.execute(
        "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`, `부가정보`) "
        "VALUES (%s,1,'agent_message','claude','{\"쪽\": 3}')",
        (run,),
    )
    cur.execute(
        "SELECT JSON_VALUE(`부가정보`, '$.쪽') FROM `연구_기록` WHERE `실행_번호`=%s",
        (run,),
    )
    assert cur.fetchone()[0] == "3"


# 모델 선택(JSON)은 저장되고, JSON 이 아닌 값은 거절된다
def test_모델_설정_JSON(rdb):
    user = seed_user(rdb)
    cur = rdb.cursor()
    cur.execute(
        'UPDATE `연구_사용자` SET `모델_설정`=\'{"anthropic": "claude-haiku-5-5"}\' WHERE `번호`=%s',
        (user,),
    )
    cur.execute(
        "SELECT JSON_VALUE(`모델_설정`, '$.anthropic') FROM `연구_사용자` WHERE `번호`=%s",
        (user,),
    )
    assert cur.fetchone()[0] == "claude-haiku-5-5"
    with pytest.raises(pymysql.MySQLError) as error:
        cur.execute(
            "UPDATE `연구_사용자` SET `모델_설정`='json 아님' WHERE `번호`=%s", (user,)
        )
    assert errno_of(error) in CHECK_FAIL


# ---------- 사용자·인증 ----------
# 같은 토큰 해시는 두 사용자가 가질 수 없다
def test_토큰_해시_중복_차단(rdb):
    token = fake_hash()
    cur = rdb.cursor()
    sql = (
        "INSERT INTO `연구_사용자` (`고유식별자`, `토큰_해시`, `복구코드_해시`, `토큰_발급시각`) "
        "VALUES (%s,%s,%s,UTC_TIMESTAMP(6))"
    )
    cur.execute(sql, (uid(), token, fake_hash()))
    with pytest.raises(pymysql.MySQLError) as error:
        cur.execute(sql, (uid(), token, fake_hash()))
    assert errno_of(error) in DUPLICATE


# 토큰과 복구 코드가 같은 값이면 거절
def test_토큰과_복구코드_같은값_차단(rdb):
    same = fake_hash()
    with pytest.raises(pymysql.MySQLError) as error:
        rdb.cursor().execute(
            "INSERT INTO `연구_사용자` (`고유식별자`, `토큰_해시`, `복구코드_해시`, `토큰_발급시각`) "
            "VALUES (%s,%s,%s,UTC_TIMESTAMP(6))",
            (uid(), same, same),
        )
    assert errno_of(error) in CHECK_FAIL


# 폐기 시각 없이 폐기 상태로 바꿀 수 없다
def test_폐기에는_폐기시각_필수(rdb):
    user = seed_user(rdb)
    with pytest.raises(pymysql.MySQLError) as error:
        rdb.cursor().execute(
            "UPDATE `연구_사용자` SET `상태`='revoked' WHERE `번호`=%s", (user,)
        )
    assert errno_of(error) in CHECK_FAIL


# 복구: 같은 사용자 번호를 유지한 채 토큰·복구 코드를 새 값으로 바꾸고, 옛 값으로는 더 찾을 수 없다
def test_복구코드로_토큰_교체(rdb):
    old_token, old_recovery = fake_hash(), fake_hash()
    cur = rdb.cursor()
    cur.execute(
        "INSERT INTO `연구_사용자` (`고유식별자`, `토큰_해시`, `복구코드_해시`, `토큰_발급시각`) "
        "VALUES (%s,%s,%s,UTC_TIMESTAMP(6))",
        (uid(), old_token, old_recovery),
    )
    user = cur.lastrowid
    conv, _ = seed_run(rdb, user=user)
    new_token, new_recovery = fake_hash(), fake_hash()
    # 앱이 쓸 복구 문장: 코드 일치·사용 중·최근 복구 후 최소 간격을 한 문장에서 확인해 경쟁에도 한 번만 성공한다
    rotate = (
        "UPDATE `연구_사용자` SET `토큰_해시`=%s, `복구코드_해시`=%s, `토큰_발급시각`=UTC_TIMESTAMP(6), "
        "`복구시각`=UTC_TIMESTAMP(6) WHERE `복구코드_해시`=%s AND `상태`='active' "
        "AND (`복구시각` IS NULL OR `복구시각` < UTC_TIMESTAMP(6) - INTERVAL 10 MINUTE)"
    )
    assert cur.execute(rotate, (new_token, new_recovery, old_recovery)) == 1
    # 같은 복구 코드를 다시 쓰면 변경 0건(한 번만 쓸 수 있다)
    assert cur.execute(rotate, (fake_hash(), fake_hash(), old_recovery)) == 0
    # 새 복구 코드가 맞아도 최소 간격 안의 연속 복구는 변경 0건
    assert cur.execute(rotate, (fake_hash(), fake_hash(), new_recovery)) == 0
    cur.execute("SELECT COUNT(*) FROM `연구_사용자` WHERE `토큰_해시`=%s", (old_token,))
    assert cur.fetchone()[0] == 0
    cur.execute("SELECT `번호` FROM `연구_사용자` WHERE `토큰_해시`=%s", (new_token,))
    assert cur.fetchone()[0] == user
    assert user_of_conv(rdb, conv) == user  # 연구 데이터는 그대로 같은 사용자 것


# 폐기한 사용자는 복구 코드로 되살릴 수 없다
def test_폐기_사용자_복구_불가(rdb):
    recovery = fake_hash()
    cur = rdb.cursor()
    cur.execute(
        "INSERT INTO `연구_사용자` (`고유식별자`, `토큰_해시`, `복구코드_해시`, `토큰_발급시각`, `상태`, `폐기시각`) "
        "VALUES (%s,%s,%s,UTC_TIMESTAMP(6),'revoked',UTC_TIMESTAMP(6))",
        (uid(), fake_hash(), recovery),
    )
    changed = cur.execute(
        "UPDATE `연구_사용자` SET `토큰_해시`=%s WHERE `복구코드_해시`=%s AND `상태`='active'",
        (fake_hash(), recovery),
    )
    assert changed == 0


# ---------- 사용자 간 격리(DB가 막는 것) ----------
# 중복방지 키는 대화 안에서만 유일: 다른 사용자는 같은 키를 쓸 수 있고, 같은 대화 안에서는 거절
def test_중복방지_키_범위(rdb):
    conv_a, _ = seed_run(rdb, key="same-key")
    seed_run(rdb, key="same-key")  # 다른 사용자의 같은 키는 허용
    with pytest.raises(pymysql.MySQLError) as error:
        add_run(rdb, conv_a, "same-key")
    assert errno_of(error) in DUPLICATE


# A의 지식이 B의 대화를 가리키면 거절
def test_지식_다른_사용자_대화_연결_차단(rdb):
    user_a = seed_user(rdb)
    conv_b, _ = seed_run(rdb)
    with pytest.raises(pymysql.MySQLError) as error:
        insert_knowledge(rdb, user_a, conv=conv_b)
    assert errno_of(error) in FK_FAIL


# A의 대화에 B의 실행을 섞어 넣으면 거절
def test_지식_다른_대화의_실행_연결_차단(rdb):
    conv_a, _ = seed_run(rdb)
    _, run_b = seed_run(rdb)
    with pytest.raises(pymysql.MySQLError) as error:
        insert_knowledge(rdb, user_of_conv(rdb, conv_a), conv=conv_a, run=run_b)
    assert errno_of(error) in FK_FAIL


# 대화를 비우고 실행만 채워 소유 검사를 피하는 시도는 거절
def test_지식_실행만_채우기_차단(rdb):
    conv, run = seed_run(rdb)
    with pytest.raises(pymysql.MySQLError) as error:
        insert_knowledge(rdb, user_of_conv(rdb, conv), run=run)
    assert errno_of(error) in CHECK_FAIL


# 근거 기록은 같은 실행의 기록이어야 한다
def test_지식_다른_실행의_근거_차단(rdb):
    conv, run = seed_run(rdb)
    _, other_run = seed_run(rdb)
    other_event = seed_event(rdb, other_run)
    with pytest.raises(pymysql.MySQLError) as error:
        insert_knowledge(
            rdb, user_of_conv(rdb, conv), conv=conv, run=run, evidence=other_event
        )
    assert errno_of(error) in FK_FAIL


# 근거 없는 지식은 '검증됨'이 될 수 없고, 근거가 있으면 된다
def test_지식_검증에는_근거_필수(rdb):
    conv, run = seed_run(rdb)
    user = user_of_conv(rdb, conv)
    with pytest.raises(pymysql.MySQLError) as error:
        insert_knowledge(rdb, user, conv=conv, run=run, verify="verified")
    assert errno_of(error) in CHECK_FAIL
    event = seed_event(rdb, run)
    insert_knowledge(rdb, user, conv=conv, run=run, evidence=event, verify="verified")


# 지식 검색은 사용자 조건으로 자기 것만 나온다(양성 대조: 같은 주제의 남의 지식이 실제로 있다)
def test_지식_검색_사용자별_분리(rdb):
    conv_a, run_a = seed_run(rdb)
    conv_b, run_b = seed_run(rdb)
    user_a, user_b = user_of_conv(rdb, conv_a), user_of_conv(rdb, conv_b)
    mine = insert_knowledge(rdb, user_a, conv=conv_a, run=run_a)
    theirs = insert_knowledge(rdb, user_b, conv=conv_b, run=run_b)
    cur = rdb.cursor()
    cur.execute(
        "SELECT COUNT(*) FROM `연구_지식` WHERE `주제`='가상 주제' AND `번호` IN (%s, %s)",
        (mine, theirs),
    )
    assert cur.fetchone()[0] == 2
    cur.execute(
        "SELECT `번호` FROM `연구_지식` WHERE `사용자_번호`=%s AND `주제` LIKE %s AND `상태`='active'",
        (user_a, "%가상%"),
    )
    assert [row[0] for row in cur.fetchall()] == [mine]


# 공개 서지는 함께 쓰고, 접근·발췌는 사용자마다 따로(한 사용자·한 출처에 한 행)
def test_자료접근_사용자별_분리(rdb):
    user_a, user_b = seed_user(rdb), seed_user(rdb)
    source = seed_source(rdb)
    cur = rdb.cursor()
    sql = "INSERT INTO `연구_자료접근` (`사용자_번호`, `출처_번호`, `접근_수준`, `발췌`) VALUES (%s,%s,%s,%s)"
    cur.execute(sql, (user_a, source, "fulltext", "A의 발췌"))
    cur.execute(sql, (user_b, source, "metadata", None))
    with pytest.raises(pymysql.MySQLError) as error:
        cur.execute(sql, (user_a, source, "abstract", None))
    assert errno_of(error) in DUPLICATE
    cur.execute(
        "SELECT `접근_수준`, `발췌` FROM `연구_자료접근` WHERE `사용자_번호`=%s AND `출처_번호`=%s",
        (user_b, source),
    )
    assert cur.fetchone() == ("metadata", None)


# ---------- 무결성(v1.1 유지) ----------
# 버전이 같을 때만 상태가 바뀌므로 같은 승인을 두 번 처리해도 한 번만 반영된다
def test_HITL_정상_흐름과_낡은_버전_차단(rdb):
    _, run = seed_run(rdb)
    cur = rdb.cursor()
    request_id = hitl_request(rdb, run)
    hitl_decision(rdb, run, request_id)
    update = "UPDATE `연구_실행` SET `상태_버전`=`상태_버전`+1 WHERE `번호`=%s AND `상태_버전`=%s"
    assert cur.execute(update, (run, 0)) == 1  # 기대한 버전이면 성공
    assert cur.execute(update, (run, 0)) == 0  # 같은 승인의 재처리는 변경 0건


# 요청 하나에 결정은 하나만
def test_같은_요청키_중복_승인_차단(rdb):
    _, run = seed_run(rdb)
    request_id = hitl_request(rdb, run)
    hitl_decision(rdb, run, request_id, seq=2)
    with pytest.raises(pymysql.MySQLError) as error:
        hitl_decision(rdb, run, request_id, seq=3)
    assert errno_of(error) in DUPLICATE


# 식별자 없는 승인 요청은 거절
def test_HITL_요청식별자_필수(rdb):
    _, run = seed_run(rdb)
    with pytest.raises(pymysql.MySQLError) as error:
        rdb.cursor().execute(
            "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`) VALUES (%s,1,'hitl_request','system')",
            (run,),
        )
    assert errno_of(error) in CHECK_FAIL


# 어느 요청에 대한 답인지 없는 결정은 거절
def test_결정은_요청행을_가리켜야_함(rdb):
    _, run = seed_run(rdb)
    with pytest.raises(pymysql.MySQLError) as error:
        rdb.cursor().execute(
            "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`, `요청_식별자`, `대상_단계`, "
            "`대상_버전`, `결정`, `승인자`) VALUES (%s,1,'hitl_decision','human','k1','hitl1',0,'approved','user')",
            (run,),
        )
    assert errno_of(error) in CHECK_FAIL


@pytest.mark.parametrize(
    "override",
    [{"stage": "hitl2"}, {"version": 5}, {"key": "다른키"}],
    ids=["대상단계_불일치", "대상버전_불일치", "요청키_불일치"],
)
# 요청한 것과 다른 대상을 승인하면 거절
def test_승인_대상_불일치_차단(rdb, override):
    _, run = seed_run(rdb)
    request_id = hitl_request(rdb, run)
    with pytest.raises(pymysql.MySQLError) as error:
        hitl_decision(rdb, run, request_id, **override)
    assert errno_of(error) in FK_FAIL


# 일반 기록을 승인 요청처럼 가리키면 거절
def test_요청이_아닌_이벤트에는_승인_불가(rdb):
    _, run = seed_run(rdb)
    other = seed_event(rdb, run)
    with pytest.raises(pymysql.MySQLError) as error:
        hitl_decision(rdb, run, other)
    assert errno_of(error) in FK_FAIL


# 일반 기록에 요청 식별자와 대상을 채워 승인 요청처럼 꾸미는 위조는 저장부터 거절된다
def test_일반_기록의_요청_위조_차단(rdb):
    _, run = seed_run(rdb)
    with pytest.raises(pymysql.MySQLError) as error:
        rdb.cursor().execute(
            "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`, `요청_식별자`, `대상_단계`, `대상_버전`) "
            "VALUES (%s,1,'agent_message','claude','k1','hitl1',0)",
            (run,),
        )
    assert errno_of(error) in CHECK_FAIL


# 다른 연구의 요청에는 승인할 수 없다
def test_다른_연구의_요청에는_승인_불가(rdb):
    _, run_a = seed_run(rdb)
    _, run_b = seed_run(rdb)
    request_id = hitl_request(rdb, run_a)
    with pytest.raises(pymysql.MySQLError) as error:
        hitl_decision(rdb, run_b, request_id)
    assert errno_of(error) in FK_FAIL


# 출처 번호 없는 출처 사용 기록은 거절
def test_출처_이벤트는_source_id_필수(rdb):
    _, run = seed_run(rdb)
    with pytest.raises(pymysql.MySQLError) as error:
        rdb.cursor().execute(
            "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`) VALUES (%s,1,'source_use','claude')",
            (run,),
        )
    assert errno_of(error) in CHECK_FAIL


# 같은 공개 출처를 두 연구가 써도 연구마다 추적된다
def test_재사용_출처의_연구별_추적(rdb):
    _, run_a = seed_run(rdb)
    _, run_b = seed_run(rdb)
    source = seed_source(rdb)
    cur = rdb.cursor()
    for run in (run_a, run_b):
        cur.execute(
            "INSERT INTO `연구_기록` (`실행_번호`, `순번`, `기록_종류`, `행위자`, `출처_번호`) "
            "VALUES (%s,1,'source_use','claude',%s)",
            (run, source),
        )
    query = "SELECT DISTINCT `출처_번호` FROM `연구_기록` WHERE `실행_번호`=%s AND `출처_번호` IS NOT NULL"
    cur.execute(query, (run_b,))
    assert [row[0] for row in cur.fetchall()] == [source]


# 한 연구 안에서 기록 순번은 겹치지 않는다
def test_연구_이벤트_순번_중복_차단(rdb):
    _, run = seed_run(rdb)
    seed_event(rdb, run)
    with pytest.raises(pymysql.MySQLError) as error:
        seed_event(rdb, run)
    assert errno_of(error) in DUPLICATE


# 존재하지 않는 대화에는 연구를 만들 수 없다
def test_없는_대화에_연구_생성_차단(rdb):
    with pytest.raises(pymysql.MySQLError) as error:
        add_run(rdb, 999999999, uid()[:30])
    assert errno_of(error) in FK_FAIL


# 존재하지 않는 사용자에게는 대화를 만들 수 없다
def test_없는_사용자에_대화_생성_차단(rdb):
    with pytest.raises(pymysql.MySQLError) as error:
        rdb.cursor().execute(
            "INSERT INTO `연구_대화` (`사용자_번호`, `고유식별자`, `제목`) VALUES (999999999,%s,'x')",
            (uid(),),
        )
    assert errno_of(error) in FK_FAIL


# 같은 외부 자료는 한 번만 등록(앱은 1062를 받으면 기존 행을 다시 조회한다)
def test_같은_출처_중복_등록_차단(rdb):
    seed_source(rdb, external_id="same-id")
    with pytest.raises(pymysql.MySQLError) as error:
        seed_source(rdb, external_id="same-id")
    assert errno_of(error) in DUPLICATE


# 한 보고서에서 같은 인용 표시는 한 번만
def test_보고서_인용키_중복_차단(rdb):
    _, run = seed_run(rdb)
    source = seed_source(rdb)
    cur = rdb.cursor()
    cur.execute(
        "INSERT INTO `연구_보고서` (`고유식별자`, `실행_번호`, `판번호`, `제목`, `본문`) VALUES (%s,%s,1,'가상 보고서','본문')",
        (uid(), run),
    )
    report = cur.lastrowid
    sql = (
        "INSERT INTO `연구_보고서_출처` (`보고서_번호`, `출처_번호`, `인용_표시`, `검증_결과`, `인용시_접근수준`) "
        "VALUES (%s,%s,'[1]','verified','abstract')"
    )
    cur.execute(sql, (report, source))
    with pytest.raises(pymysql.MySQLError) as error:
        cur.execute(sql, (report, source))
    assert errno_of(error) in DUPLICATE


# ---------- 접근 권한 ----------
@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM `연구_기록` WHERE `번호`=-1",
        "UPDATE `연구_기록` SET `행위자`='x' WHERE `번호`=-1",
        "DELETE FROM `연구_실행` WHERE `번호`=-1",
        "UPDATE `연구_출처` SET `제목`='x' WHERE `번호`=-1",
        "UPDATE `연구_보고서` SET `제목`='x' WHERE `번호`=-1",
        "DELETE FROM `연구_사용자` WHERE `번호`=-1",
        "UPDATE `연구_사용자` SET `고유식별자`='x' WHERE `번호`=-1",
        "UPDATE `연구_대화` SET `사용자_번호`=1 WHERE `번호`=-1",
        "UPDATE `연구_실행` SET `대화_번호`=1 WHERE `번호`=-1",
        "UPDATE `연구_실행` SET `중복방지_키`='x' WHERE `번호`=-1",
        "UPDATE `연구_자료접근` SET `사용자_번호`=1 WHERE `번호`=-1",
        "UPDATE `연구_지식` SET `사용자_번호`=1 WHERE `번호`=-1",
        "UPDATE `연구_지식` SET `내용`='x' WHERE `번호`=-1",
        "SELECT * FROM `역사연구실_개발`.`개발_기록` LIMIT 1",
    ],
    ids=[
        "이벤트삭제",
        "이벤트수정",
        "연구삭제",
        "출처_제목수정",
        "보고서수정",
        "사용자삭제",
        "사용자_식별자수정",
        "대화_주인수정",
        "실행_대화수정",
        "실행_중복방지키수정",
        "자료접근_주인수정",
        "지식_주인수정",
        "지식_내용수정",
        "개발팀DB접근",
    ],
)
# 최소 권한: 삭제, 기록 수정, 주인·식별자 변경, 상대 팀 접근은 거절(대상 행이 없는 문장이라 권한이 잘못돼도 지워지는 행이 없다)
# 구조 변경(DDL) 거절은 권한이 잘못되면 실제로 실행되고 되돌릴 수 없으므로 아래 격리 DB 시험으로 분리했다
def test_연구팀_계정_금지_작업(rdb, sql):
    with pytest.raises(pymysql.MySQLError) as error:
        rdb.cursor().execute(sql)
    assert errno_of(error) in DENIED


# 업무에 필요한 수정은 허용(열 단위 권한에서도 수정시각이 자동 갱신된다)
def test_연구팀_계정_허용_작업(rdb):
    conv, run = seed_run(rdb)
    user = user_of_conv(rdb, conv)
    source = seed_source(rdb)
    cur = rdb.cursor()
    cur.execute(
        "INSERT INTO `연구_자료접근` (`사용자_번호`, `출처_번호`) VALUES (%s,%s)",
        (user, source),
    )
    access = cur.lastrowid
    cur.execute("SELECT `수정시각` FROM `연구_자료접근` WHERE `번호`=%s", (access,))
    before = cur.fetchone()[0]
    cur.execute(
        "DO SLEEP(0.01)"
    )  # 같은 마이크로초에 갱신되어 차이가 안 보이는 일을 막는다
    cur.execute(
        "UPDATE `연구_자료접근` SET `접근_수준`='abstract', `발췌`='가상 초록' WHERE `번호`=%s",
        (access,),
    )
    assert cur.rowcount == 1
    cur.execute("SELECT `수정시각` FROM `연구_자료접근` WHERE `번호`=%s", (access,))
    assert cur.fetchone()[0] > before  # 열 단위 권한이어도 수정시각이 실제로 갱신된다
    cur.execute("UPDATE `연구_실행` SET `상태`='running' WHERE `번호`=%s", (run,))
    assert cur.rowcount == 1
    cur.execute("UPDATE `연구_대화` SET `제목`='새 제목' WHERE `번호`=%s", (conv,))
    assert cur.rowcount == 1
    cur.execute(
        "UPDATE `연구_사용자` SET `마지막접속시각`=UTC_TIMESTAMP(6) WHERE `번호`=%s",
        (user,),
    )
    assert cur.rowcount == 1
    event = seed_event(rdb, run)
    knowledge = insert_knowledge(rdb, user, conv=conv, run=run, evidence=event)
    cur.execute(
        "UPDATE `연구_지식` SET `검증_상태`='verified', `검증_메모`='근거 기록 대조' WHERE `번호`=%s",
        (knowledge,),
    )
    assert cur.rowcount == 1


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE `개발_기록` SET `요약`='x' WHERE `번호`=-1",
        "DELETE FROM `개발_기록` WHERE `번호`=-1",
        "DELETE FROM `개발_메시지` WHERE `번호`=-1",
        "SELECT * FROM `역사연구실_연구`.`연구_기록` LIMIT 1",
    ],
    ids=["이벤트수정", "이벤트삭제", "메시지삭제", "연구팀DB접근"],
)
# 개발팀 계정도 기록을 고치거나 지울 수 없다
def test_개발팀_계정_금지_작업(ddb, sql):
    with pytest.raises(pymysql.MySQLError) as error:
        ddb.cursor().execute(sql)
    assert errno_of(error) in DENIED


# 120(수집용 원본_ID·발생시각) 적용 여부. 적용 전에는 예전 열만으로 시험한다
def dev_collect_ready(conn):
    cur = conn.cursor()
    cur.execute(
        "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() "
        "AND table_name = '개발_메시지' AND column_name IN ('원본_ID', '발생시각')"
    )
    return cur.fetchone()[0] == 2


# 개발팀 계정의 정상 기록
def test_개발팀_계정_기록_가능(ddb):
    cur = ddb.cursor()
    cur.execute(
        "INSERT INTO `개발_대화` (`오르카_세션번호`, `에이전트`, `제목`) VALUES (%s,'claude','가상')",
        (uid(),),
    )
    conv = cur.lastrowid
    if dev_collect_ready(ddb):
        cur.execute(
            "INSERT INTO `개발_메시지` (`대화_번호`, `순번`, `역할`, `보낸이`, `내용`, `내용_해시`, `원본_ID`, `발생시각`) "
            "VALUES (%s,1,'user','user','가상 메시지',REPEAT('0',64),%s,UTC_TIMESTAMP(6))",
            (conv, f"test:{uid()}"),
        )
    else:
        cur.execute(
            "INSERT INTO `개발_메시지` (`대화_번호`, `순번`, `역할`, `보낸이`, `내용`, `내용_해시`) "
            "VALUES (%s,1,'user','user','가상 메시지',REPEAT('0',64))",
            (conv,),
        )
    cur.execute("SELECT COUNT(*) FROM `개발_메시지` WHERE `대화_번호`=%s", (conv,))
    assert cur.fetchone()[0] == 1


# 수집 도구 저장(sync): 두 번 넣어도 한 번만 저장되고, 원본 ID는 대소문자를 구분한다(롤백되어 남지 않음)
def test_수집_저장_멱등과_원본_ID_구분(ddb):
    if not dev_collect_ready(ddb):
        pytest.skip("120_dev_collect.sql 미적용: 수집 저장 시험은 적용 후 실행")
    from datetime import datetime

    from scripts import collect_dev as cd

    key, when = uid(), datetime(2026, 12, 13, 1, 2, 3, 456789)
    batch = cd.Batch()
    batch.conversations[key] = cd.Conversation(key, "claude", "가상 대화", when)
    for i, origin in enumerate((f"test:{key}/a", f"test:{key}/A"), 1):
        batch.messages.append(cd.Message(key, i, "user", "user", "claude", f"가상 {i}", origin, when))
    batch.records.append(cd.Record(f"test:{key}#r", when, "개발팀", "decision", "가상 요약", "가상 상세", "test"))
    first = cd.sync(ddb, batch, commit=False)
    second = cd.sync(ddb, batch, commit=False)
    assert (first.conversations, first.messages, first.records) == (1, 2, 1)
    assert second.inserted == 0
    cur = ddb.cursor()
    cur.execute("SELECT `발생시각` FROM `개발_메시지` WHERE `원본_ID` = %s", (f"test:{key}/a",))
    assert cur.fetchone()[0] == when  # 원본 시각을 그대로(마이크로초까지) 보존


# ---------- 유효 권한(비파괴) ----------
# [이유] 거절 시험만으로는 "허용하지 않은 권한이 하나도 없다"를 보이지 못한다.
# 각 계정이 information_schema 로 자기 직접 권한을 읽어 900 권한 파일과 정확히 같은지 본다(읽기만 한다).
# 범위: 계정에 직접 준 권한만 대조한다. PUBLIC 등 역할로 받는 권한은 시험 전 점검(SHOW GRANTS·적용 역할)과 별도로 본다.
GRANT_RE = re.compile(
    r"GRANT (.+?)\s+ON `([^`]+)`\.(\*|`[^`]+`) TO '([^']+)'@'([^']+)'", re.DOTALL
)
PRIV_RE = re.compile(r"(\w+)(?:\s*\(([^)]*)\))?")


# 900 권한 파일에서 계정별 기대 권한(DB 단위·테이블 단위·열 단위)을 읽는다
def expected_privileges(user: str, filename: str = "900_local_grants.sql"):
    schema, table, column = set(), set(), set()
    for statement in statements(filename):
        match = GRANT_RE.match(statement)
        if not match or match.group(4) != user:
            continue
        privileges, database, target = match.group(1), match.group(2), match.group(3)
        for name, columns in PRIV_RE.findall(privileges):
            if columns:
                column |= {
                    (database, target.strip("`"), c.strip(" `\n"), name)
                    for c in columns.split(",")
                }
            elif target == "*":
                schema.add((database, name))
            else:
                table.add((database, target.strip("`"), name))
    return schema, table, column


def actual_privileges(connection):
    cur = connection.cursor()
    me = "CONCAT(\"'\", SUBSTRING_INDEX(CURRENT_USER(), '@', 1), \"'@'\", SUBSTRING_INDEX(CURRENT_USER(), '@', -1), \"'\")"

    # 권한 행과 함께 "남에게 다시 줄 수 있음(WITH GRANT OPTION)" 여부도 읽는다
    def rows(columns, view):
        cur.execute(
            f"SELECT {columns}, is_grantable FROM information_schema.{view} WHERE grantee = {me}"  # noqa: S608 (열·뷰 이름은 이 파일의 고정값, 외부 입력 없음)
        )
        found = cur.fetchall()
        return {row[:-1] for row in found}, {row[-1] for row in found}

    glob, g1 = rows("privilege_type", "user_privileges")
    schema, g2 = rows("table_schema, privilege_type", "schema_privileges")
    table, g3 = rows("table_schema, table_name, privilege_type", "table_privileges")
    column, g4 = rows(
        "table_schema, table_name, column_name, privilege_type", "column_privileges"
    )
    cur.execute("SELECT CURRENT_USER(), CURRENT_ROLE()")
    account, role = cur.fetchone()
    return {
        "account": account,
        "role": role,
        "global": {r[0] for r in glob},
        "direct": (schema, table, column),
        "grantable": g1 | g2 | g3 | g4,
    }


TEAM_ACCOUNTS = {"research": "ahrl_research_user", "dev": "ahrl_dev_user"}


# 범위: 계정에 직접 준 권한만. 역할(PUBLIC 포함)로 받는 권한은 시험 전 점검에서 따로 본다
@pytest.mark.parametrize("team", ["research", "dev"])
def test_직접_권한이_권한_파일과_같음(team):
    connection = _connect_or_skip(team)
    try:
        actual = actual_privileges(connection)
        user = TEAM_ACCOUNTS[team]
        assert actual["account"] == f"{user}@127.0.0.1"  # 팀에 맞는 로컬 전용 계정
        assert actual["role"] is None  # 켜진 역할 없음
        assert actual["global"] == {"USAGE"}  # 서버 전체 권한 없음
        assert actual["grantable"] <= {"NO"}  # 남에게 다시 줄 수 있는 권한 없음
        assert actual["direct"] == expected_privileges(user)
    finally:
        connection.close()


# ---------- 구조 변경(DDL) 거절: 폐기 가능한 격리 DB에서만 ----------
# 권한이 잘못되어 있으면 CREATE·DROP 이 실제로 실행되고 되돌릴 수 없다. 그래서 기본은 건너뛴다.
# 실행 조건(모두 만족해야 한다): 접속 주소가 이 컴퓨터(127.0.0.1·localhost), 연결된 DB 이름이 시험 전용 접두어
# zz_ddl_시험_ 로 시작, AHRL_DDL_TEST_DB 에 같은 이름을 사용자가 직접 적어 동의. 클라우드·실제 DB는 이름이 달라 실행되지 않는다.
# 대상도 덜 위험하게 둔다: 시험마다 난수 이름의 탐침을 쓰고 없는 것을 확인한 뒤 삭제·변경을 시도한다(권한이 있으면 1051 등으로 실패해 시험이 잡는다).
# CREATE 는 권한이 잘못되면 탐침이 남으므로 폐기할 DB에서만 의미가 있다. 권한 검사가 존재 확인보다 먼저인지는 격리 DB 실측 전 미검증이다.
DDL_PREFIX = "zz_ddl_시험_"
# {probe} 는 시험마다 새로 만든 난수 이름이고, 실행 전에 그 이름의 테이블이 없음을 확인한다
DDL_CASES = [
    "CREATE TABLE `{probe}` (`번호` INT)",
    "DROP TABLE `{probe}`",
    "ALTER TABLE `{probe}` ADD COLUMN x INT",
]


@pytest.mark.parametrize("team", ["research", "dev"])
@pytest.mark.parametrize("sql", DDL_CASES, ids=["생성", "삭제", "변경"])
def test_DDL_거절_격리DB(team, sql):
    target = (os.getenv("AHRL_DDL_TEST_DB") or "").strip()
    if not target.startswith(DDL_PREFIX):
        pytest.skip("격리 시험 DB 미지정: 실제 DB에서는 DDL 거절 시험을 하지 않는다")
    connection = _connect_or_skip(team)
    try:
        cur = connection.cursor()
        cur.execute("SELECT DATABASE()")
        database = cur.fetchone()[0]
        if connection.host not in ("127.0.0.1", "localhost") or database != target:
            pytest.skip(f"격리 시험 DB가 아님({database}): 실행하지 않음")
        probe = f"zz_probe_{secrets.token_hex(8)}"
        cur.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = %s",
            (probe,),
        )
        assert cur.fetchone()[0] == 0  # 지우거나 바꿀 실제 대상이 없다
        with pytest.raises(pymysql.MySQLError) as error:
            cur.execute(sql.format(probe=probe))
        assert errno_of(error) in DENIED
    finally:
        connection.close()
