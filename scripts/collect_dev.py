"""개발팀 기록 수집·이중 저장 도구(C-1: PC별 로컬 MariaDB + Layerbase 통합).

수집원(읽기 전용)
- Orca 대화: %APPDATA%\\orca\\agent-session-domain.db 의 사용자·AI 메시지(완료된 턴만). 도구 출력·내부 추론은 저장하지 않는다.
- AI↔AI 메일: %APPDATA%\\orca\\orchestration.db 의 원본 메일. 채팅 안의 전달본은 원본 ID가 확인될 때만 중복으로 제외한다.
- 주요 개발 기록: docs/04_records/개발일지_*.md 의 '## ' 절(절이 바뀌면 새 행 — 정정은 새 행 원칙).

[흐름] 원본 읽기 -> 마스킹 -> 로컬 저장(먼저) -> (허용 시) 클라우드 저장. 두 DB 모두 원본_ID 로 없는 것만 넣어
       중복을 막고, 빠진 것은 다음 동기화 때 다시 채운다(누락 복구). 앱 계정의 SELECT·INSERT 만 쓴다.
[클라우드] 사람이 검토한 묶음만 보낸다(--dry-run --cloud 로 지문 확인 → --once --cloud --reviewed). 자동 전송은 없다
           (사용자 결정 12/14: 자동 전송 차단). --watch 는 로컬 저장 전용이다.
[보안] 출력은 건수만. 본문·비밀값·접속 주소는 출력하지 않는다. 저장 전 비밀값을 가린다.
       클라우드 대화의 식별자는 환경 설정의 AHRL_COLLECT_ID_KEY(32자 이상 무작위 값)로 가명화한다.
       여러 PC에서 같은 기록을 전송할 때는 같은 키를 유지한다. 개발일지 전용 전송에는 키가 필요 없다.

실행 예
  미리 보기(DB 쓰기 없음): .venv\\Scripts\\python.exe -m scripts.collect_dev --dry-run
  클라우드 후보(로컬 확정분만 조회): .venv\\Scripts\\python.exe -m scripts.collect_dev --dry-run --cloud
  일괄(로컬만):            .venv\\Scripts\\python.exe -m scripts.collect_dev --once
  검토한 묶음만 전송:      .venv\\Scripts\\python.exe -m scripts.collect_dev --once --cloud --reviewed <지문>
                          (순서: --once 로 로컬 저장 → --dry-run --cloud 로 검토 파일·지문 확인 → 전송. 전송 때는 새로 수집하지 않는다)
  실시간 로컬 저장:        .venv\\Scripts\\python.exe -m scripts.collect_dev --watch
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import unicodedata
from collections import Counter
from contextlib import closing
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

import pymysql

from backend.db import DbConfigError, _is_loopback, connect_settings, load_settings

ROOT = Path(__file__).resolve().parents[1]
RECORDS_DIR = ROOT / "docs" / "04_records"
AGENTS = {"claude", "codex", "antigravity"}
# 검토용으로 쓰는 전송 묶음(Git 제외 폴더). 검사를 통과한 내용만 담긴다
BUNDLE_PATH = ROOT / "tools" / "ai_workspace" / "collect" / "upload_bundle.json"
ID_MAX = 512  # 원본_ID 열 길이. 넘으면 자르지 않고 보류한다
KST = timezone(timedelta(hours=9))
STABLE_AFTER = timedelta(minutes=10)  # 일지는 마지막 수정 뒤 이 시간이 지나야 수집한다(편집 중 중간본 방지. 마감 때는 10분 뒤 --once 또는 다음 동기화)


def orca_dir() -> Path:
    return Path(os.environ.get("APPDATA", "")) / "orca"


# ---------- 수집 결과 ----------
@dataclass
class Conversation:
    key: str  # 오르카_세션번호
    agent: str
    title: str
    started: datetime


@dataclass
class Message:
    conv_key: str
    seq: int
    role: str
    sender: str
    receiver: str | None
    content: str
    origin: str
    occurred: datetime


@dataclass
class Record:
    origin: str
    occurred: datetime
    actor: str
    kind: str
    summary: str
    detail: str
    ref: str
    recorded: datetime | None = None  # 일지에 처음 적은 것이 확인된 시각(UTC). 모르면 비움
    recorded_source: str | None = None


@dataclass
class Batch:
    conversations: dict[str, Conversation] = field(default_factory=dict)
    messages: list[Message] = field(default_factory=list)
    records: list[Record] = field(default_factory=list)
    held: dict[str, int] = field(default_factory=dict)  # 보류 사유별 건수(저장하지 않음)

    def hold(self, reason: str) -> None:
        self.held[reason] = self.held.get(reason, 0) + 1


# ---------- 마스킹 ----------
SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL), "[가림:개인키]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), "[가림:키]"),
    (re.compile(r"\bsk_(?:live|test)?_?[A-Za-z0-9]{16,}"), "[가림:키]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[가림:키]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "[가림:키]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), "[가림:키]"),
    (re.compile(r"\bxox[abpr]-[A-Za-z0-9\-]{10,}"), "[가림:키]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=\-]{16,}"), "Bearer [가림:토큰]"),
    # 접속 문자열 안의 비밀번호(scheme://사용자:비밀번호@호스트)
    (re.compile(r"([a-z][a-z0-9+.\-]*://[^\s:/@]+:)[^\s@/]+@", re.IGNORECASE), r"\1[가림]@"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), "[가림:토큰]"),
    # 설정 형식(이름=값)의 비밀값: 이름에 PASSWORD·SECRET·TOKEN·API_KEY 가 들어간 줄의 값
    (re.compile(r"(?im)^(\s*[A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|API_KEY|PEPPER)[A-Z0-9_]*\s*[=:]\s*)\S.*$"), r"\1[가림]"),
    # mysql_native_password 해시(* + 40자리 16진수)
    (re.compile(r"\*[0-9A-F]{40}\b"), "[가림:해시]"),
    # 개인 이메일(커밋 서명용 noreply 주소는 개인정보가 아니라 남긴다)
    (re.compile(r"\b(?!noreply@)[A-Za-z0-9][A-Za-z0-9._%+\-]*@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b"), "[가림:이메일]"),
    # 사용자 폴더 경로(Windows·UNC·유닉스 홈): 사용자명과 그 아래 경로까지 가린다(공백 있는 이름 포함)
    (re.compile(r"(?i)(?:\b[A-Z]:|(?<![\w:])/[a-z](?=/Users/)|\\\\[\w.\-]+(?:\\[\w$]+)?)?[\\/]{1,2}(?:Users|home)[\\/]{1,2}[^\r\n\"'`|<>*?]+"), "[가림:사용자경로]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "[가림:키]"),
    (re.compile(r"(?i)([?&](?:key|api_key|apikey|token|access_token|password)=)[^&\s\"']+"), r"\1[가림]"),
    (re.compile(r"\*[0-9A-Fa-f]{40}\b"), "[가림:해시]"),
    # Layerbase 호스트 이름(접속 주소는 기록하지 않는다)
    (re.compile(r"\b[a-z0-9][a-z0-9.\-]*\.layerbase\.[a-z.]+(?::\d{2,5})?\b", re.IGNORECASE), "[가림:호스트]"),
]
ENV_SECRET_KEY = re.compile(r"(PASSWORD|SECRET|TOKEN|API_KEY|PEPPER)$")
DB_PREFIXES = ("DEV_DB", "RESEARCH_DB", "CLOUD_DEV_DB", "CLOUD_RESEARCH_DB")
CLOUD_ID_KEY = "AHRL_COLLECT_ID_KEY"


class Masker:
    """알려진 비밀값(충분히 긴 값만)과 구조화된 비밀 패턴을 가린다. 값은 메모리에만 두고 출력하지 않는다."""

    def __init__(self, env: dict[str, str], identities: set[str] | None = None):
        literals = set()
        for name, value in env.items():
            value = (value or "").strip()
            if ENV_SECRET_KEY.search(name) and len(value) >= 12:
                literals.add(value)
        # 로컬의 짧은 비밀번호(4자리 등)는 일반 낱말을 망가뜨리지 않게 앞뒤 경계가 있을 때만 가린다
        self.short = sorted(
            {v for n, raw in env.items() if n.endswith("PASSWORD") and 4 <= len(v := (raw or "").strip()) < 12},
            key=len,
            reverse=True,
        )
        self.hosts = set()
        self.ports = set()
        for prefix in DB_PREFIXES:
            host = (env.get(f"{prefix}_HOST") or "").strip()
            if host and not _is_loopback(host):
                self.hosts.add(host)
                port = (env.get(f"{prefix}_PORT") or "").strip()
                if port.isdigit():
                    self.ports.add(port)
        # 긴 값부터 바꿔 일부만 가려지는 일을 막는다
        self.literals = sorted(literals, key=len, reverse=True)
        # 클라우드 재검사에서만 쓴다. 로컬에 남기는 본문·ID에는 영향을 주지 않는다.
        names = (identities or set()) | {env.get(f"{prefix}_USER", "") for prefix in DB_PREFIXES}
        self.cloud_names = tuple(
            re.compile(r"(?<!\w)" + re.escape(name) + r"(?!\w)", re.IGNORECASE)
            for name in names if name and name.casefold() not in {"user", "사용자"}
        )
        self.cloud_ports = {
            port for prefix in DB_PREFIXES if (port := env.get(f"{prefix}_PORT", "")).isascii() and port.isdecimal()
        }
        self.cloud_secrets = tuple(
            value for name, value in env.items()
            if value and (ENV_SECRET_KEY.search(name) or name in {"RESEARCH_ACCESS_CODE", CLOUD_ID_KEY})
        )
        self.cloud_id_key = env.get(CLOUD_ID_KEY, "")

    @property
    def knows_cloud_host(self) -> bool:
        return bool(self.hosts)

    def __call__(self, text: str) -> str:
        for value in self.literals:
            text = text.replace(value, "[가림]")
        for value in self.short:
            text = re.sub(r"(?<![0-9A-Za-z])" + re.escape(value) + r"(?![0-9A-Za-z])", "[가림]", text)
        for host in sorted(self.hosts, key=len, reverse=True):
            # 호스트 뒤의 :포트 까지 함께 가린다
            text = re.sub(re.escape(host) + r"(?::\d{2,5})?", "[가림:호스트]", text, flags=re.IGNORECASE)
        for port in self.ports:
            # 숫자 전역 치환은 정상 글을 망가뜨리므로 'PORT=값'·'포트 값' 같은 구조화된 위치만 가린다
            text = re.sub(r"(?i)(\bport\b\s*[=:]?\s*|포트\s*[=:]?\s*(?:\d{2,5}\s*(?:→|->)\s*)?)" + port + r"\b", r"\1[가림:포트]", text)
        for pattern, replacement in SECRET_PATTERNS:
            text = pattern.sub(replacement, text)
        return text


def read_env() -> dict[str, str]:
    """backend.db 와 같은 규칙으로 .env 를 읽는다(프로세스 환경 우선, 환경에 올리지 않음)."""
    from backend import db

    values = {} if db._load_dotenv_disabled() else db.DotEnv(
        db.ROOT / ".env", encoding="utf-8", interpolate=True, override=False
    ).dict()
    merged = {k: v or "" for k, v in values.items()}
    # 프로세스 환경 값이 있으면 그 값이 실제로 쓰이므로 그것도 가린다
    for name, value in os.environ.items():
        if name in merged or ENV_SECRET_KEY.search(name) or name.endswith(("_HOST", "_PORT", "_USER")) or name in {
            "RESEARCH_ACCESS_CODE", CLOUD_ID_KEY,
        }:
            merged[name] = value
    return merged


# ---------- 수집 ----------
def open_ro(path: Path) -> sqlite3.Connection:
    # 읽기 전용 URI. 사용 중인 WAL 파일을 복사·삭제하거나 immutable 로 우회하지 않는다
    if not path.is_file():
        raise FileNotFoundError(path.name)
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)


def from_ms(value) -> datetime | None:
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    return datetime.fromtimestamp(value / 1000, UTC).replace(tzinfo=None)


def from_sqlite_utc(value) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def origin_ok(batch: Batch, origin: str) -> bool:
    if len(origin) > ID_MAX:
        batch.hold("원본 ID가 너무 김")
        return False
    return True


def in_project(record: dict, root: Path) -> bool:
    """세션의 작업 폴더가 이 프로젝트인지 본다(다른 폴더에서 연 Orca 대화는 수집하지 않는다)."""
    workspace = ((record.get("location") or {}).get("workspaceId") or "").split("::", 1)
    if len(workspace) != 2 or not workspace[1]:
        return False
    return os.path.normcase(os.path.normpath(workspace[1])) == os.path.normcase(os.path.normpath(str(root)))


SESSION_HANDLE = re.compile(r"^orca_session_id:([0-9a-f\-]{8,64})$")
TERMINAL_HANDLE = re.compile(r"^term_[0-9a-f\-]{8,64}$")


def collect_orca(batch: Batch, mask: Masker, now: datetime, session_db: Path, mail_db: Path, root: Path = ROOT) -> None:
    """Orca 대화와 메일을 모은다. 두 파일은 각각 짧은 읽기 전용 스냅샷으로 읽는다(시점 차이는 다음 동기화로 맞춘다)."""
    with closing(open_ro(mail_db)) as mail:
        mail_rows = mail.execute(
            "SELECT id, from_handle, to_handle, subject, body, type, created_at, sequence FROM messages"
        ).fetchall()

    with closing(open_ro(session_db)) as chat:
        providers: dict[str, str] = {}
        outside: set[str] = set()  # 프로젝트 밖으로 확인된 세션
        for sid, record_json in chat.execute("SELECT session_id, record_json FROM agent_session_records"):
            record = json.loads(record_json)
            agent = record.get("provider")
            if not in_project(record, root):
                outside.add(sid)
                if agent in AGENTS:
                    batch.hold("프로젝트 밖 세션 제외")
                continue
            if agent not in AGENTS:
                continue
            started = from_ms(record.get("createdAt"))
            if started is None:
                batch.hold("세션 시작 시각 없음")
                continue
            providers[sid] = agent
            title = mask(record.get("conversationName") or f"{agent} 세션 {sid[:8]}")[:200]
            batch.conversations[sid] = Conversation(sid, agent, title, started)

        turn_state, openers = {}, set()
        for sid, item_id, state, opener in chat.execute(
            "SELECT session_id, item_id, lifecycle_state, opener_item_id FROM journal_items WHERE kind='turn'"
        ):
            turn_state[(sid, item_id)] = state
            if opener:
                openers.add((sid, opener))  # 턴을 연 사용자 메시지 = 제출·수락이 끝난 메시지
        # 제출이 수락(accepted)된 사용자 메시지(진행 중 턴에 덧붙인 메시지 포함)
        accepted = {
            (sid, item_id)
            for sid, item_id in chat.execute(
                "SELECT session_id, item_id FROM journal_submission_attempts "
                "WHERE dispatch_state = 'accepted' AND accepted_sequence IS NOT NULL"
            )
        }
        rows = chat.execute(
            "SELECT session_id, item_id, ordinal, message_role, turn_item_id, payload_json FROM journal_items "
            "WHERE kind='message' AND message_role IN ('user','assistant') AND hidden=0 ORDER BY session_id, ordinal"
        ).fetchall()

    # 메일 주소 판정: 프로젝트 세션이면 에이전트 이름, 터미널 형식이면 그 주소, 프로젝트 밖 세션·형식 미확인은 표시
    def who(handle: str) -> tuple[str, str | None]:
        found = SESSION_HANDLE.match(handle or "")
        if found:
            sid = found.group(1)
            if sid in providers:
                return providers[sid], sid
            return ("outside" if sid in outside else "unknown_session"), None
        if TERMINAL_HANDLE.match(handle or ""):
            return handle, None
        return "unknown", None

    # 메일을 먼저 판정한다. 실제로 저장 후보가 된 원본 ID만 채팅 전달본 제외의 근거로 쓴다
    stored_mail: set[str] = set()
    for mid, frm, to, subject, body, kind, created, seq in mail_rows:
        occurred = from_sqlite_utc(created)
        if occurred is None:
            batch.hold("메일 시각 없음")
            continue
        sender, sender_sid = who(frm)
        receiver, receiver_sid = who(to)
        if "outside" in (sender, receiver):
            batch.hold("프로젝트 밖 세션과의 메일 보류")
            continue
        owner_sid, box = (receiver_sid, "mail-in") if receiver_sid else (sender_sid, "mail-out")
        if owner_sid is None:
            batch.hold("메일 주인 에이전트 미확인")
            continue
        origin = f"orca-mail:{mid}"
        if not origin_ok(batch, origin):
            continue
        key = f"{box}:{owner_sid}"
        if key not in batch.conversations:
            owner = providers[owner_sid]
            label = "받은 메일함" if box == "mail-in" else "보낸 메일함"
            started = batch.conversations[owner_sid].started
            batch.conversations[key] = Conversation(key, owner, f"{owner} 에이전트 {label}", started)
        content = mask(f"[{kind}] {subject}\n\n{body}".strip())
        batch.messages.append(Message(key, int(seq), "agent_mail", sender, receiver, content, origin, occurred))
        stored_mail.add(mid)

    for sid, item_id, ordinal, role, turn_item, payload_json in rows:
        if sid not in batch.conversations:
            continue
        payload = json.loads(payload_json)
        body = payload.get("body") or {}
        occurred = from_ms(payload.get("observedAt"))
        if occurred is None:
            batch.hold("메시지 시각 없음")
            continue
        delivered = body.get("from") or {}
        orch = delivered.get("orchestration") if isinstance(delivered, dict) else None
        if orch is not None:
            linked = [m.get("messageId") for m in orch.get("messages") or [] if isinstance(m, dict)]
            if not (linked and all(mid in stored_mail for mid in linked)):
                # 원본이 나중에 들어올 수 있어 append-only 저장 전에 보류한다(영구 중복 방지)
                batch.hold("전달 메일의 원본 미확인 보류")
            continue  # 원본 메일이 따로 저장되므로 전달본은 저장하지 않는다
        # 완성본만: AI 메시지는 턴이 정상 완료(completed)된 것, 사용자 메시지는 그에 더해 턴을 연(제출·수락된) 것.
        # 진행 중은 다음 동기화, 중단·근거 없음은 본문 불변을 보장할 수 없어 보류
        state = turn_state.get((sid, turn_item)) if turn_item else None
        if role == "user" and ((sid, item_id) in openers or (sid, item_id) in accepted):
            state = "completed"
        if state is None and item_id.startswith("legacy:"):
            state = "completed"  # Orca 가 가져온 지난 대화 기록(이미 끝난 대화라 바뀌지 않음)
        if state != "completed":
            if state != "running":
                batch.hold("완료 확인 안 된 메시지 보류")
            continue
        text = "\n".join(b.get("text", "") for b in body.get("blocks") or [] if b.get("type") == "text").strip()
        if not text:
            continue
        origin = f"orca:{sid}/{item_id}"
        if not origin_ok(batch, origin):
            continue
        agent = providers[sid]
        sender, receiver = ("user", agent) if role == "user" else (agent, "user")
        batch.messages.append(Message(sid, int(ordinal), role, sender, receiver, mask(text), origin, occurred))


FENCE = re.compile(r"^\s*(```|~~~)")
LOG_NAME = re.compile(r"^개발일지_(\d{4})-(\d{2})-(\d{2})\.md$")


def split_sections(text: str) -> list[tuple[str, str]]:
    """'## ' 제목으로 절을 나눈다. 코드 블록 안의 '## '는 제목으로 보지 않는다."""
    sections, heading, lines, in_fence = [], None, [], False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            if heading is not None:
                sections.append((heading, "\n".join(lines).strip()))
            heading, lines = line[3:].strip(), []
        elif heading is not None:
            lines.append(line)
    if heading is not None:
        sections.append((heading, "\n".join(lines).strip()))
    return sections


RECORDED_SOURCE = "Orca 도구 기록(확인한 첫 쓰기)"  # 세션 ID 등 식별자를 넣지 않는다


def journal_evidence(base: Path | None = None):
    """(일지 파일명, 제목) -> 처음 적은 시각(UTC) 또는 None. Orca 원본을 읽지 못하면 모두 None(지어내지 않는다)."""
    from tools.verification.journal_times import (  # 순환 참조라 여기서 읽는다
        first_write,
        tool_writes,
    )

    try:
        writes = tool_writes(base)
    except (OSError, sqlite3.Error, ValueError):
        print("[기록시각] Orca 원본을 읽지 못해 비워 둡니다")
        writes = []

    def lookup(file_name: str, heading: str) -> datetime | None:
        found = first_write(writes, file_name, heading)
        # 첫 관측이 파일 전체 쓰기면 그보다 먼저 적혔을 수 있다(늦은 시각을 최초로 저장하지 않는다)
        if not found or found[1] == "Write":
            return None
        return found[0].astimezone(UTC).replace(tzinfo=None)

    return lookup


def collect_records(
    batch: Batch, mask: Masker, now: datetime, records_dir: Path = RECORDS_DIR, recorded_at=None
) -> None:
    for path in sorted(records_dir.glob("개발일지_*.md")):
        match = LOG_NAME.match(path.name)
        if not match:
            continue
        modified = datetime.fromtimestamp(path.stat().st_mtime, UTC).replace(tzinfo=None)
        if now - modified < STABLE_AFTER:
            batch.hold("일지 편집 중(다음 동기화)")
            continue
        # 일지 날짜 자정(KST)을 대표 시각으로 쓴다(실제 발생 시각이 아님을 상세에 밝힌다)
        day = datetime(*map(int, match.groups()), tzinfo=KST).astimezone(UTC).replace(tzinfo=None)
        seen: dict[str, int] = {}
        sections = split_sections(path.read_text(encoding="utf-8"))
        titles = Counter(heading for heading, _ in sections)
        for heading, body in sections:
            seen[heading] = seen.get(heading, 0) + 1
            # 안정적 절 식별자(제목 + 같은 제목 중 몇 번째) + 개정 해시. 절 순서가 바뀌어도 ID 는 같다
            # ID 에는 원문을 넣지 않는다: 가린 제목의 지문 + 같은 제목 순번 + 가린 내용의 개정 지문
            summary = mask(heading)[:300]
            detail = mask(f"[시각: {path.stem[5:]} 일지 날짜 대표값]\n{body}")
            section = hashlib.sha256(mask(heading).encode()).hexdigest()[:16]
            revision = hashlib.sha256(f"{summary}\n{detail}".encode()).hexdigest()[:16]
            origin = f"devlog:{path.name}#{section}~{seen[heading]}@{revision}"
            if not origin_ok(batch, origin):
                continue
            ref = f"docs/04_records/{path.name}"
            # 같은 제목이 두 번 있으면 어느 절의 쓰기인지 가릴 수 없어 비운다
            recorded = recorded_at(path.name, heading) if recorded_at and titles[heading] == 1 else None
            source = RECORDED_SOURCE if recorded else None
            batch.records.append(Record(origin, day, "개발팀", "decision", summary, detail, ref, recorded, source))


def gather(mask: Masker, now: datetime | None = None, base: Path | None = None) -> Batch:
    now = now or datetime.now(UTC).replace(tzinfo=None)
    base = base or orca_dir()
    batch = Batch()
    collect_orca(batch, mask, now, base / "agent-session-domain.db", base / "orchestration.db")
    collect_records(batch, mask, now, RECORDS_DIR, journal_evidence(base))
    return batch


# ---------- 저장 ----------
def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Result:
    conversations: int = 0
    messages: int = 0
    records: int = 0
    already: int = 0
    conflicts: int = 0  # 같은 원본 ID인데 내용·시각·순번 등이 다르거나, 다른 ID가 같은 (대화, 순번)을 차지함
    unmapped: int = 0  # 대화 번호를 찾지 못해 넣지 못한 메시지
    ok: set[str] = field(default_factory=set)  # 이 DB에 같은 내용으로 확인된 원본 ID(새로 넣음 + 이미 있음)

    @property
    def inserted(self) -> int:
        return self.conversations + self.messages + self.records

    @property
    def clean(self) -> bool:
        return self.conflicts == 0 and self.unmapped == 0


def _existing(cursor, sql: str, origins: list[str]) -> dict[str, tuple]:
    """원본 ID 목록의 기존 행을 500개씩 나눠 읽는다(ID 원본, 비교할 불변 필드)."""
    found: dict[str, tuple] = {}
    for i in range(0, len(origins), 500):
        chunk = origins[i : i + 500]
        cursor.execute(sql.format(marks=",".join(["%s"] * len(chunk))), chunk)
        for row in cursor.fetchall():
            found[row[0]] = tuple(row[1:])
    return found


def _put(cursor, insert_sql: str, select_sql: str, wanted: dict[str, tuple], key, result: Result, counter: str) -> None:
    """원본 ID별로 기존 행과 불변 필드를 비교하고, 없는 것만 일반 INSERT 한다(INSERT IGNORE 를 쓰지 않는다)."""
    existing = _existing(cursor, select_sql, list(wanted))
    for origin, row in wanted.items():
        if origin in existing:
            if existing[origin] == key(row):
                result.already += 1
                result.ok.add(origin)
            else:
                result.conflicts += 1
            continue
        try:
            cursor.execute(insert_sql, row)
        except pymysql.err.IntegrityError as error:
            if not (error.args and error.args[0] == 1062):
                raise
            again = _existing(cursor, select_sql, [origin])  # 동시 실행 등으로 먼저 들어왔는지 다시 본다
            if again.get(origin) == key(row):
                result.already += 1
                result.ok.add(origin)
            else:
                result.conflicts += 1  # 다른 원본 ID가 같은 (대화, 순번)을 차지함 등
            continue
        setattr(result, counter, getattr(result, counter) + 1)
        result.ok.add(origin)


MESSAGE_SELECT = (
    "SELECT `원본_ID`, `대화_번호`, `순번`, `역할`, `보낸이`, `받는이`, `내용_해시`, `발생시각` "
    "FROM `개발_메시지` WHERE `원본_ID` IN ({marks})"
)
RECORD_SELECT = (
    "SELECT `원본_ID`, `발생시각`, `행위자`, `기록_종류`, `요약`, SHA2(`상세`, 256), `참조` "
    "FROM `개발_기록` WHERE `원본_ID` IN ({marks})"
)


def has_record_time(cursor) -> bool:
    """기록시각 열(db/130)이 있는 DB인지 본다. 없는 DB(적용 전 PC)에는 그 열 없이 저장한다."""
    cursor.execute("SHOW COLUMNS FROM `개발_기록` LIKE '기록시각%'")
    return len(cursor.fetchall()) == 2


def sync(connection, batch: Batch, commit: bool = True) -> Result:
    """원본_ID 로 없는 것만 넣고, 있는 것은 불변 필드를 대조한다(로컬·클라우드 공통). 커밋 성공 뒤에만 결과를 돌려준다."""
    result = Result()
    with connection.cursor() as cursor:
        cursor.execute("SELECT `오르카_세션번호`, `에이전트`, `시작시각` FROM `개발_대화`")
        known = {key: (agent, started) for key, agent, started in cursor.fetchall()}
        bad: set[str] = set()  # 같은 세션 키인데 에이전트·시작시각이 다른 대화(잘못된 부모에 붙이지 않는다)
        for c in batch.conversations.values():
            if c.key in known:
                if known[c.key] != (c.agent, c.started):
                    result.conflicts += 1
                    bad.add(c.key)
                continue
            try:
                cursor.execute(
                    "INSERT INTO `개발_대화` (`오르카_세션번호`, `에이전트`, `제목`, `시작시각`) VALUES (%s,%s,%s,%s)",
                    (c.key, c.agent, c.title, c.started),
                )
                result.conversations += 1
            except pymysql.err.IntegrityError as error:
                if not (error.args and error.args[0] == 1062):
                    raise
        cursor.execute("SELECT `오르카_세션번호`, `번호` FROM `개발_대화`")
        conv_ids = {key: number for key, number in cursor.fetchall() if key not in bad}

        def collect(items, build):
            # 같은 원본 ID가 묶음 안에서 서로 다른 값이면 마지막 값으로 덮지 않고 충돌로 남긴다
            wanted, clash = {}, set()
            for item in items:
                row = build(item)
                if row is None:
                    continue
                if item.origin in wanted and wanted[item.origin] != row:
                    clash.add(item.origin)
                wanted[item.origin] = row
            result.conflicts += len(clash)
            return {k: v for k, v in wanted.items() if k not in clash}

        def message_row(m):
            if m.conv_key in bad:
                return None  # 부모 대화 충돌로 이미 집계
            if m.conv_key not in conv_ids:
                result.unmapped += 1
                return None
            return (
                conv_ids[m.conv_key], m.seq, m.role, m.sender, m.receiver, m.content, content_hash(m.content), m.origin, m.occurred
            )

        wanted = collect(batch.messages, message_row)
        _put(
            cursor,
            "INSERT INTO `개발_메시지` (`대화_번호`, `순번`, `역할`, `보낸이`, `받는이`, `내용`, `내용_해시`, `원본_ID`, `발생시각`) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            MESSAGE_SELECT,
            wanted,
            lambda row: (row[0], row[1], row[2], row[3], row[4], row[6], row[8]),
            result,
            "messages",
        )
        # 기록시각은 새 행을 넣을 때만 함께 저장한다(앱 계정에는 UPDATE 가 없다). 기존 행 대조에는 쓰지 않는다
        timed = any(r.recorded for r in batch.records) and has_record_time(cursor)

        def record_row(r):
            row = (r.occurred, r.actor, r.kind, r.summary, r.detail, r.ref, r.origin)
            return (*row, r.recorded, r.recorded_source) if timed else row

        columns = "`발생시각`, `행위자`, `기록_종류`, `요약`, `상세`, `참조`, `원본_ID`"
        if timed:
            columns += ", `기록시각`, `기록시각_근거`"
        wanted = collect(batch.records, record_row)
        _put(
            cursor,
            f"INSERT INTO `개발_기록` ({columns}) VALUES ({','.join(['%s'] * (9 if timed else 7))})",  # noqa: S608 - 고정 열 이름
            RECORD_SELECT,
            wanted,
            lambda row: (row[0], row[1], row[2], row[3], content_hash(row[4]), row[5]),
            result,
            "records",
        )
    if commit:
        connection.commit()
    return result


def load_local(connection) -> Batch:
    """로컬 DB에 커밋된 수집 행 전체를 읽는다. 클라우드에는 이것을 보낸다(원본이 지워지거나 일지가 바뀌어도
    로컬에 확정된 행은 다음 동기화 때 빠짐없이 전송된다. 원본_ID 가 없는 수동 기록은 보내지 않는다)."""
    batch = Batch()
    with connection.cursor() as cursor:
        cursor.execute("SELECT `오르카_세션번호`, `에이전트`, `제목`, `시작시각` FROM `개발_대화`")
        for key, agent, title, started in cursor.fetchall():
            batch.conversations[key] = Conversation(key, agent, title, started)
        cursor.execute(
            "SELECT d.`오르카_세션번호`, m.`순번`, m.`역할`, m.`보낸이`, m.`받는이`, m.`내용`, m.`원본_ID`, m.`발생시각` "
            "FROM `개발_메시지` m JOIN `개발_대화` d ON d.`번호` = m.`대화_번호`"
        )
        batch.messages = [Message(*row) for row in cursor.fetchall()]
        added = ", `기록시각`, `기록시각_근거`" if has_record_time(cursor) else ""
        cursor.execute(
            f"SELECT `원본_ID`, `발생시각`, `행위자`, `기록_종류`, `요약`, `상세`, `참조`{added} "  # noqa: S608 - 고정 열 이름
            "FROM `개발_기록` WHERE `원본_ID` IS NOT NULL"
        )
        batch.records = [Record(*row) for row in cursor.fetchall()]
    return batch


# ---------- 실행 ----------
def local_settings() -> dict:
    settings = load_settings("dev")
    if not _is_loopback(settings["host"]):
        raise DbConfigError("로컬 저장은 루프백 주소의 DEV_DB_* 로만 합니다")
    return settings


def summary(batch: Batch) -> str:
    held = ", ".join(f"{k} {v}" for k, v in sorted(batch.held.items())) or "없음"
    return (
        f"대화 {len(batch.conversations)}, 메시지 {len(batch.messages)}, 기록 {len(batch.records)} / 보류: {held}"
    )


def report(target: str, result: Result) -> None:
    print(
        f"[{target}] 새로 저장 대화 {result.conversations}·메시지 {result.messages}·기록 {result.records}, "
        f"이미 있음 {result.already}, 충돌 {result.conflicts}, 대화 매핑 실패 {result.unmapped}"
    )


def open_target(target: str):
    # 매번 설정을 새로 읽는다(비밀번호·포트가 바뀌어도 다음 주기에 반영)
    return connect_settings(local_settings() if target == "local" else load_settings("cloud_dev"))


def store(target: str, batch: Batch, settings: dict | None = None) -> Result:
    # settings 를 주면 다시 읽지 않는다(검토 지문을 확인한 그 대상에 접속)
    with connect_settings(settings) if settings else open_target(target) as connection:
        return sync(connection, batch)


# 가릴 규칙에 걸리지 않아도 자격 증명일 수 있는 문맥. 걸린 행은 고치지 않고 클라우드로 보내지 않는다
RISKY = re.compile(
    r"(?i)identified\s+(?:by|via)\s|\b(?:mysql|mariadb)\b[^\n]*\s(?:-p|--password[=\s])\s*[^\s-]"
    r"|(?:\b[\w_]*(?:password|passwd|secret|api[_-]?key|token|pepper)|\bpwd|\bpin|\bauthorization|"
    r"\baccess_code|비밀번호|암호|접속\s*코드|복구\s*코드)[\x22\x27\x60]?\s*(?:[=:]|은|는|을|를)"
    r"\s*[\x22\x27\x60]?(?:[A-Za-z0-9_./+~=-]{4,}|Bearer\s+\S+)"
    r"|(?:password|passwd|pwd|비밀번호|암호|pin)\s*[\x22\x27\x60]?[0-9](?:[ -]?[0-9]){3}(?![0-9])"
    r"|\b(?:glpat-|hf_|sk-proj-|sk-ant-)[\w-]{12,}"
    r"|(?<![a-z0-9])[a-f0-9]{64}(?![a-z0-9])|\$2[aby]\$|\$argon2\w*\$"
)

CLOUD_RISKS = {
    "계정·개인 식별 후보": re.compile(
        r"(?i)[\w.%+\-]+@[\w.\-]+\.[a-z]{2,}|\bahrl_[a-z_]+_user\b"
        r"|(?:PC\s*사용자명|Windows\s*(?:사용자|계정)|사용자명|제\s*이름)\s*(?:은|는|:|=)\s*\w{2,}"
        r"|(?<!\d)(?:\+82[ .-]?|0)1[016789][ .-]?\d{3,4}[ .-]?\d{4}(?!\d)"
        r"|github\.com[:/][\w.-]+/AI_Historical_Research_Lab\b"
    ),
    "비공개 자료 참조": re.compile(r"(?i)\b(?:02_course|07_fastapi\.md|orca_practical_reference)\b|01_references[\\/]+appendix"),
    "로컬 경로": re.compile(
        # 한글에 붙은 드라이브 경로도 잡고, https:// 같은 URL의 끝 글자는 제외한다.
        r"(?i)(?<![a-z0-9_])[a-z]:[\\/]+[^\s\\/]|\\\\(?:[\w.\-$]+\\)+[^\s\\/]+"
        r"|(?<![\w:/])/(?:mnt|tmp|opt|var|users|home)/[^\s/]+"
        r"|file://|(?:~|%USERPROFILE%|%APPDATA%)[\\/][^\s\\/]+"
    ),
    "접속 주소·포트": re.compile(
        r"(?i)\b(?:mysql|mariadb)(?:\+\w+)?://|\b[\w.-]+\.layerbase\.[a-z.]+"
        r"|(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])|\[::1\]"
        r"|(?:\b(?:port|direct|pooler)\b|포트)[^\r\n]{0,20}?(?<!\d)\d{2,5}(?!\d)"
        r"|\b(?:localhost|[a-z0-9][\w.-]*\.[a-z]{2,}):\d{2,5}\b"
    ),
    "자격 증명 후보": RISKY,
}
ORCA_IN_TEXT = re.compile(
    r"(?i)orca_session_id:|refs/orca/checkpoints/|\bmsg_[a-f0-9]{10,}\b"
    r"|\b[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\b"
)


def cloud_risks(mask: Masker, *values: str | None, identifier: bool = False) -> set[str]:
    """클라우드 보류 유형만 돌려준다. 정규화는 검사에만 쓰고 값은 그대로 둔다."""
    risks = set()
    for value in values:
        if value is None:
            continue
        text = unicodedata.normalize("NFKC", unquote(value))
        if mask(text) != text:
            risks.add("마스킹 필요")
        if any(re.search(r"(?<!\w)" + re.escape(secret) + r"(?!\w)", text) for secret in mask.cloud_secrets):
            risks.add("설정 비밀값")
        if any(regex.search(text) for regex in mask.cloud_names):
            risks.add("알려진 계정·이름")
        risks.update(label for label, regex in CLOUD_RISKS.items() if regex.search(text))
        if not identifier:
            if ORCA_IN_TEXT.search(text):
                risks.add("Orca 식별자")
            if any(re.search(r"(?<!\d)" + re.escape(port) + r"(?!\d)", text) for port in mask.cloud_ports):
                risks.add("접속 주소·포트")
    return risks


def screen(batch: Batch, mask: Masker) -> Batch:
    """저장할 문자열 전체를 검사한다. 대화·메시지 ID는 가명으로만 내보낼 예정이다."""
    safe = Batch()
    for c in batch.conversations.values():
        if cloud_risks(mask, c.agent, c.title) or cloud_risks(mask, c.key, identifier=True):
            safe.hold("대화")
        else:
            safe.conversations[c.key] = c
    for m in batch.messages:
        if m.conv_key not in safe.conversations:
            safe.hold("메시지(상위 대화 보류 또는 없음)")
        elif cloud_risks(mask, m.role, m.content, m.sender, m.receiver) or cloud_risks(
            mask, m.origin, m.conv_key, identifier=True
        ):
            safe.hold("메시지")
        else:
            safe.messages.append(m)
    for r in batch.records:
        if cloud_risks(mask, r.summary, r.detail, r.ref, r.actor, r.kind, r.origin, r.recorded_source):
            safe.hold("기록")
        else:
            safe.records.append(r)
    return safe


def _cloud_plan(mask: Masker, records_only: bool) -> Batch:
    with open_target("local") as connection:
        pending = load_local(connection)
    if records_only:
        # 지금의 일지 판본에 있는 절만 보낸다(로컬에 남은 옛 판본·따로 쓴 기록은 제외)
        current = Batch()
        collect_records(current, mask, datetime.now(UTC).replace(tzinfo=None), RECORDS_DIR)
        origins = {r.origin for r in current.records}
        pending = Batch(records=[r for r in pending.records if r.origin in origins])
    return screen(pending, mask)


def _with_cloud_aliases(batch: Batch, key: str) -> Batch:
    if not batch.conversations:
        return batch
    if len(key) < 32:
        raise DbConfigError(f"클라우드 대화 전송에는 {CLOUD_ID_KEY}에 32자 이상의 전용 무작위 값이 필요합니다")

    def alias(kind: str, source_id: str) -> str:
        # 두 PC가 같은 전용 키를 사용해야 같은 원본의 가명이 계속 일치한다.
        return hmac.digest(key.encode(), f"collect/v1/{kind}\0{source_id}".encode(), "sha256").hex()

    aliases = {key: alias("conversation", key) for key in batch.conversations}
    return Batch(
        conversations={aliases[c.key]: replace(c, key=aliases[c.key]) for c in batch.conversations.values()},
        messages=[
            replace(m, conv_key=aliases[m.conv_key], origin=alias("message", m.origin))
            for m in batch.messages
        ],
        records=batch.records,
        held=batch.held,
    )


def bundle_text(batch: Batch) -> str:
    """전송 묶음의 모든 저장 값을 순서에 상관없이 같은 글로 만든다(검토 파일·지문 공용)."""
    rows = {
        name: sorted(
            json.dumps(asdict(item), ensure_ascii=False, sort_keys=True, default=str) for item in items
        )
        for name, items in (
            ("conversations", batch.conversations.values()),
            ("messages", batch.messages),
            ("records", batch.records),
        )
    }
    return json.dumps(rows, ensure_ascii=False, indent=1, sort_keys=True)


def target_id(settings: dict) -> str:
    """DB 대상(주소·포트·이름)의 식별 지문. 값 자체는 남기지 않는다."""
    text = f"{settings['host'].lower()}|{settings['port']}|{settings['database']}"
    return hashlib.sha256(text.encode()).hexdigest()


def fingerprint(batch: Batch, settings: dict) -> str:
    """검토 지문. 묶음 내용이나 전송 대상이 달라지면 값이 달라진다."""
    return hashlib.sha256(f"{target_id(settings)}\n{bundle_text(batch)}".encode()).hexdigest()[:16]


def push_cloud(reviewed: str, records_only: bool = False) -> Result | None:
    """검사를 통과한 로컬 확정 행만 클라우드에 대조·전송한다.

    지금 보낼 묶음의 지문이 reviewed 와 같을 때만 보낸다. 다르면 접속하지 않고 None 을 돌려준다.
    """
    mask = make_masker(identities=_local_identities())
    pending = _with_cloud_aliases(_cloud_plan(mask, records_only), mask.cloud_id_key)
    settings = load_settings("cloud_dev")  # 지문 확인과 접속에 같은 값을 쓴다
    if fingerprint(pending, settings) != reviewed:
        return None
    print(f"[클라우드 전송 후보] {summary(pending)}")
    if not (pending.conversations or pending.records):
        return Result()
    return store("cloud", pending, settings)


def error_text(error: Exception) -> str:
    # 드라이버 오류 원문에는 계정·주소가 있을 수 있어 종류와 번호만 보인다
    code = error.args[0] if error.args and isinstance(error.args[0], int) else "-"
    return f"{type(error).__name__} (코드 {code})"


@lru_cache(maxsize=1)
def _local_identities() -> set[str]:
    names = {getpass.getuser()}
    git = shutil.which("git")
    if git:
        try:
            result = subprocess.run(  # noqa: S603 - 고정된 로컬 git config 읽기 명령
                [git, "config", "--get-regexp", r"^user\.(name|email)$"],
                cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=3,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return names
        names.update(value.strip() for line in result.stdout.splitlines() if (value := line.partition(" ")[2]))
    return names


def make_masker(*, identities: set[str] | None = None) -> Masker:
    mask = Masker(read_env(), identities)
    if not mask.knows_cloud_host:
        # 클라우드 주소가 대화에 나온 적이 있어, 주소를 모르면 가릴 수 없으므로 저장하지 않는다
        raise DbConfigError("CLOUD_DEV_DB_HOST 가 비어 있어 접속 주소를 가릴 수 없습니다(.env 클라우드 설정 먼저)")
    return mask


def watch_step() -> None:
    """한 주기: 로컬 저장만 한다. 클라우드 설정은 가릴 주소를 알기 위해서만 읽는다."""
    try:
        local = store("local", gather(make_masker()))  # 마스커는 매 주기 새로 만든다(키·주소 교체 반영)
        if local.inserted or not local.clean:
            report("로컬", local)
    except (DbConfigError, pymysql.MySQLError, OSError, sqlite3.Error, ValueError) as error:
        print(f"[로컬] 실패: {error_text(error)}. 다음 주기에 다시 합니다")


def run_watch(interval: int) -> int:
    print(f"실시간 로컬 저장 시작: {interval}초마다 (클라우드 전송 없음, Ctrl+C 로 종료)")
    try:
        while True:
            watch_step()
            time.sleep(interval)
    except KeyboardInterrupt:
        print("종료: 로컬 저장은 완료 상태입니다")
    return 0


def run_once(cloud: bool, dry_run: bool, records_only: bool = False, reviewed: str | None = None) -> int:
    if dry_run and cloud:
        mask = make_masker(identities=_local_identities())
        pending = _cloud_plan(mask, records_only)
        print(f"[클라우드 전송 후보(로컬 확정분, 클라우드 중복 미대조)] {summary(pending)}")
        if pending.conversations and len(mask.cloud_id_key) < 32:
            print(f"실제 대화 전송 전 {CLOUD_ID_KEY} 설정이 필요합니다")
        else:
            bundle = _with_cloud_aliases(pending, mask.cloud_id_key)
            mark = fingerprint(bundle, load_settings("cloud_dev"))
            path = BUNDLE_PATH.with_name(f"{BUNDLE_PATH.stem}_{mark}.json")  # 다른 미리 보기가 덮어쓰지 않게 지문별로
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(bundle_text(bundle), encoding="utf-8")
            print(f"검토 파일: {path}")
            only = " --records-only" if records_only else ""
            print(f"검토를 마친 뒤 같은 묶음만 보내기: --once --cloud{only} --reviewed {mark}")
        print("미리 보기: 저장·클라우드 접속 없음")
        return 0
    if cloud:
        return _send_reviewed(records_only, reviewed or "")
    batch = gather(make_masker())
    print(f"수집: {summary(batch)}")
    if dry_run:
        print("미리 보기: DB 에 저장하지 않았습니다")
        return 0
    local = store("local", batch)  # 로컬을 먼저 확정한다
    report("로컬", local)
    return 0 if local.clean else 1


def _send_reviewed(records_only: bool, reviewed: str) -> int:
    """검토한 묶음만 보낸다. 새로 수집하지 않아 승인 범위가 늘어나지 않는다."""
    remote = push_cloud(reviewed, records_only)
    if remote is None:
        print("검토한 묶음과 지금 보낼 묶음이 다릅니다. 보내지 않았습니다(--dry-run --cloud 로 다시 검토)")
        return 1
    report("클라우드", remote)
    if not remote.clean:
        print("충돌·매핑 실패가 있어 클라우드 동기화가 끝나지 않았습니다(확인 필요)")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="개발팀 기록 수집·이중 저장")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="수집 건수 보기; --cloud 를 함께 주면 로컬 확정분의 전송 후보·보류 건수만 조회")
    mode.add_argument("--once", action="store_true", help="한 번 일괄 저장")
    mode.add_argument("--watch", action="store_true", help="실시간 로컬 저장(계속 실행, 클라우드 전송 없음)")
    parser.add_argument("--cloud", action="store_true", help="--dry-run(검토 파일) 또는 --once --reviewed(검토한 묶음 전송)")
    parser.add_argument("--records-only", action="store_true", help="클라우드 대상에 일지만 포함(--once 또는 --dry-run)")
    parser.add_argument("--reviewed", help="--once --cloud 에 필수: --dry-run --cloud 가 알려 준 검토 지문")
    parser.add_argument("--local-interval", type=int, default=30, help="로컬 저장 주기(초, 기본 30)")
    args = parser.parse_args(argv)
    if args.watch and args.cloud:
        print("자동 클라우드 전송은 차단했습니다. --watch 는 로컬 저장 전용이며, 전송은 --dry-run --cloud 검토 뒤에 합니다")
        return 1
    if args.records_only and (args.watch or not args.cloud):
        print("--records-only 는 --once --cloud 또는 --dry-run --cloud 에서 씁니다")
        return 1
    if bool(args.reviewed) != (args.once and args.cloud):
        print("클라우드 전송은 --dry-run --cloud 로 검토한 뒤 --once --cloud --reviewed <지문> 으로만 합니다")
        return 1
    try:
        if args.watch:
            return run_watch(max(args.local_interval, 10))
        return run_once(args.cloud, args.dry_run, args.records_only, args.reviewed)
    except KeyboardInterrupt:
        print("종료했습니다")
        return 0
    except DbConfigError as error:
        print(f"설정 오류: {error}")
        return 1
    except FileNotFoundError as error:
        print(f"수집원 없음: {error.args[0] if error.args else ''}")
        return 1
    except (pymysql.MySQLError, OSError, sqlite3.Error, ValueError) as error:
        print(f"실패: {error_text(error)}. 로컬에 저장된 것은 그대로이며 다시 실행하면 빠진 것만 채웁니다")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
