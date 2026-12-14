"""개발일지 '## ' 절이 처음 파일에 기록된 시각을 Orca 원본·git 이력과 대조한다(읽기 전용).

여기서 얻는 값은 '기록 시각'이다. 그 일이 실제로 일어난 시각이 아니다. 근거가 없으면 '확인 불가'로 둔다.
출력에는 일지 파일명·절 순번·시각만 싣고 본문과 세션 ID 는 싣지 않는다.
"""

import json
import re
import shutil
import subprocess
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime

from scripts.collect_dev import (
    KST,
    LOG_NAME,
    RECORDS_DIR,
    ROOT,
    in_project,
    open_ro,
    orca_dir,
    split_sections,
)

JOURNAL_DIR = "docs/04_records/"
PATH = r"(\"[^\"]+\"|'[^']+'|[^\s\"';|<>&]+)"
BASH_APPEND = re.compile(rf"^\s*cat\s*>>?\s*{PATH}\s*<<-?\s*[\"']?(\w+)[\"']?\s*$")
BASH_OVERWRITE = re.compile(r"^\s*cat\s*>(?!>)")  # 덧붙이기(>>)가 아닌 전체 쓰기
ANY_HEREDOC = re.compile(r"<<-?\s*[\"']?([A-Za-z_]\w*)")
PS_HERE = re.compile(r"^\s*\$(\w+)\s*=\s*@([\"'])\s*$")
PS_ADD = re.compile(
    rf"^\s*Add-Content\s+(?:-Encoding\s+\S+\s+)?(?:-(?:Literal)?Path\s+)?{PATH}(?:\s+-Encoding\s+\S+)?"
    r"\s+(?:-Value\s+)?(?:(@')|\$(\w+))\s*$"
)


def journal_name(path: str) -> str | None:
    """이 저장소의 일지를 가리키는 경로면 파일명, 아니면 None(밖의 같은 이름 파일은 제외)."""
    text = path.strip().strip("\"'").replace("\\", "/")
    prefix = f"{ROOT.as_posix()}/"
    if text.lower().startswith(prefix.lower()):
        text = text[len(prefix):]
    name = text.removeprefix("./").removeprefix(JOURNAL_DIR)
    return name if text.removeprefix("./").startswith(JOURNAL_DIR) and LOG_NAME.match(name) else None


def shell_blocks(command: str, overwrites: list[bool] | None = None) -> list[tuple[str, str]]:
    """명령을 위에서부터 읽는다. 다른 heredoc·here-string 안에 든 예제 명령은 명령으로 보지 않는다."""
    lines = command.replace("\r\n", "\n").split("\n")
    blocks, variables, index = [], {}, 0

    def take(mark: str, here_string: bool = False) -> str:
        """끝 표시까지 본문을 읽는다. 끝 표시가 없으면 빈 글(증거로 쓰지 않는다)."""
        nonlocal index
        body = []
        while index < len(lines) and not (
            lines[index].startswith(mark) if here_string else lines[index].strip() == mark
        ):
            body.append(lines[index])
            index += 1
        closed = index < len(lines)
        index += 1
        return "\n".join(body) if closed else ""

    while index < len(lines):
        line = lines[index]
        index += 1
        if append := BASH_APPEND.match(line):
            body = take(append.group(2))
            if name := journal_name(append.group(1)):
                blocks.append((name, body))
                if overwrites is not None:
                    overwrites.append(bool(BASH_OVERWRITE.match(line)))
        elif other := ANY_HEREDOC.search(line):
            take(other.group(1))
        elif add := PS_ADD.match(line):
            body = take("'@", True) if add.group(2) else variables.get(add.group(3), "")
            if name := journal_name(add.group(1)):
                blocks.append((name, body))
                if overwrites is not None:
                    overwrites.append(False)  # Add-Content 는 덧붙이기
        elif here := PS_HERE.match(line):
            variables[here.group(1)] = take(f"{here.group(2)}@", True)
        elif line.rstrip().endswith(("@'", '@"')):
            take(f"{line.rstrip()[-1]}@", True)
    return blocks


def headings(text: str) -> list[str]:
    return [heading for heading, _ in split_sections(text)]  # 코드 블록 안의 '## ' 는 제목이 아니다


def journal_blocks(name: str, inputs: dict) -> list[tuple[str, str]]:
    """도구 입력에서 (일지 파일명, 새로 넣은 글)만 돌려준다. 증거가 아니면 빈 목록."""
    if name not in ("Write", "Edit"):
        return shell_blocks(str(inputs.get("command", "")))
    target = journal_name(str(inputs.get("file_path", "")))
    if not target:
        return []
    if name == "Write":
        return [(target, str(inputs.get("content", "")))]
    old = set(headings(str(inputs.get("old_string", ""))))
    added = [h for h in headings(str(inputs.get("new_string", ""))) if h not in old]
    return [(target, "\n".join(f"## {h}" for h in added))]


def labeled_blocks(name: str, inputs: dict) -> list[tuple[str, str, str]]:
    """(도구 이름, 일지 파일명, 새로 넣은 글). 셸의 덮어쓰기 블록은 그 블록만 Write 로 적는다.

    전체 쓰기는 이미 있던 절을 다시 쓴 것일 수 있어 최초성을 증명하지 못한다.
    """
    if name in ("Write", "Edit"):
        return [(name, file_name, added) for file_name, added in journal_blocks(name, inputs)]
    overwrites: list[bool] = []
    blocks = shell_blocks(str(inputs.get("command", "")), overwrites)
    return [("Write" if whole else name, *block) for block, whole in zip(blocks, overwrites, strict=True)]


def tool_writes(base=None) -> list[tuple[datetime, str, str, str]]:
    """성공한 프로젝트 세션의 일지 쓰기: (관측 시각, 도구 이름, 일지 파일명, 새로 넣은 글)."""
    found = []
    with closing(open_ro((base or orca_dir()) / "agent-session-domain.db")) as chat:
        ours = {
            sid
            for sid, raw in chat.execute("SELECT session_id, record_json FROM agent_session_records")
            if in_project(json.loads(raw), ROOT)
        }
        for sid, raw in chat.execute("SELECT session_id, payload_json FROM journal_items WHERE kind='tool-call'"):
            if sid not in ours:
                continue
            payload = json.loads(raw)
            body = payload.get("body") or {}
            inputs, name = body.get("input"), str(body.get("name"))
            if body.get("state") != "completed" or not isinstance(inputs, dict) or not payload.get("observedAt"):
                continue
            when = datetime.fromtimestamp(payload["observedAt"] / 1000, UTC)
            found += [(when, *item) for item in labeled_blocks(name, inputs)]
    return sorted(found, key=lambda item: item[0])


def first_write(writes, file_name: str, heading: str):
    """그 일지의 '## 제목' 절을 처음 넣은 쓰기의 (시각, 도구). 없으면 None."""
    return next(
        ((when, name) for when, name, target, added in writes if target == file_name and heading in headings(added)), None
    )


def commit_times(path, heading_line: str) -> datetime | None:
    """그 제목 줄이 처음 들어온 커밋 시각(기록 시각의 상한)."""
    git = shutil.which("git")
    if not git:
        return None
    result = subprocess.run(  # noqa: S603 - 고정된 읽기 전용 git log
        [git, "log", "--reverse", "--format=%ct", f"-S{heading_line}", "--", path.relative_to(ROOT).as_posix()],
        cwd=ROOT, capture_output=True, encoding="utf-8", check=False,
    )
    lines = result.stdout.split()
    return datetime.fromtimestamp(int(lines[0]), UTC) if lines else None


def main() -> None:
    writes = tool_writes()
    totals = {"Orca 근거 있음": 0, "확인 불가": 0, "순서 모순": 0}
    for path in sorted(RECORDS_DIR.glob("개발일지_*.md")):
        if not LOG_NAME.match(path.name):
            continue
        sections = split_sections(path.read_text(encoding="utf-8"))
        repeated = Counter(heading for heading, _ in sections)
        for number, (heading, _) in enumerate(sections, 1):
            line = f"## {heading}"
            # 같은 제목이 두 번 있으면 어느 절의 쓰기인지 가릴 수 없다
            first = first_write(writes, path.name, heading) if repeated[heading] == 1 else None
            upper = commit_times(path, line)
            if first is None:
                totals["확인 불가"] += 1
                shown = "확인 불가"
            else:
                totals["Orca 근거 있음"] += 1
                shown = f"{first[0].astimezone(KST):%m-%d %H:%M:%S} KST ({first[1]})"
                if upper and first[0] > upper:
                    totals["순서 모순"] += 1
                    shown += " ※커밋보다 늦음"
            bound = f"{upper.astimezone(KST):%m-%d %H:%M}" if upper else "-"
            print(f"{path.stem[5:]} #{number:02d} | 기록 {shown} | 첫 커밋 {bound}")
    print(totals)


if __name__ == "__main__":
    main()
