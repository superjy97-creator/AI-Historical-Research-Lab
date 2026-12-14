"""일지 기록시각 증거 판정: 일지에 실제로 넣은 글만 인정한다."""

import pytest

from tools.verification.journal_times import journal_blocks, labeled_blocks

LOG = "docs/04_records/개발일지_2026-12-14.md"


@pytest.mark.parametrize(("name", "inputs"), [
    ("PowerShell", {"command": "Write-Output '개발일지_2026-12-14.md >> ## 가짜 절'"}),
    ("Bash", {"command": f"grep '## 절' {LOG} >> out.txt"}),
    ("Bash", {"command": f"cat >> notes.md <<'EOF'\n## 절\n{LOG}\nEOF"}),
    ("Write", {"file_path": "docs/INDEX.md", "content": f"{LOG}\n## 절"}),
    ("Write", {"file_path": f"C:/elsewhere/{LOG}", "content": "## 절"}),
    ("Bash", {"command": f"cat <<'OUT'\ncat >> {LOG} <<'EOF'\n## 절\nEOF\nOUT"}),
    ("PowerShell", {"command": f"Add-Content notes.md @'\n{LOG}\n## 절\n'@"}),
    ("PowerShell", {"command": f"$x=@'\nAdd-Content {LOG} @'\n## 절\n'@\nWrite-Output $x"}),
])
def test_일지에_넣지_않은_명령은_증거가_아니다(name, inputs):
    assert journal_blocks(name, inputs) == []


@pytest.mark.parametrize(("name", "inputs"), [
    ("Bash", {"command": f"cat >> {LOG} <<'EOF'\n## 절\nEOF"}),
    ("PowerShell", {"command": f"Add-Content -Encoding utf8 {LOG} @'\n## 절\n'@"}),
    ("PowerShell", {"command": f"$n=@'\n## 절\n'@\nAdd-Content {LOG} -Encoding utf8 -Value $n"}),
    ("Write", {"file_path": LOG, "content": "## 절\n"}),
])
def test_일지에_덧붙인_블록만_돌려준다(name, inputs):
    [(file_name, added)] = journal_blocks(name, inputs)
    assert file_name == "개발일지_2026-12-14.md" and "## 절" in added


def test_코드_블록_안의_제목은_절이_아니다():
    from tools.verification.journal_times import first_write

    writes = [(1, "Write", "개발일지_2026-12-14.md", "```\n## 절\n```\n")]
    assert first_write(writes, "개발일지_2026-12-14.md", "절") is None


def test_덮어쓰기_표시는_해당_블록에만_붙는다():
    target = "docs/04_records/개발일지_2026-12-01.md"
    command = (
        f"cat > {target} <<'EOF'\n## 가\nEOF\ncat >> {target} <<'EOF'\n## 나\nEOF\n"
        f"cat <<'X'\ncat > {target}\nX\ncat >> {target} <<'EOF'\n## 다\nEOF\n"
    )
    assert [(tool, added) for tool, _, added in labeled_blocks("Bash", {"command": command})] == [
        ("Write", "## 가"), ("Bash", "## 나"), ("Bash", "## 다"),
    ]
