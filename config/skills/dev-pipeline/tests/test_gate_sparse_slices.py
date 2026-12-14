"""Пропорциональные проверки при разреженных номерах slice (UC-4.S4, R-2).

Ожидания выведены из подтверждённой цели пропорционального тестирования
(SPEC: UC-4 «не требовать проверок на каждый use case»; R-2 «явно обязательные
проверки, отличные от coverage, не обходятся») и из Stage 4 SKILL.md: lead
независимо прогоняет существенные проверки для делегированной реализации.
Отсюда правила, проверяемые через настоящий CLI check_gates.py:

- slice — метка прогона, а не нумерованный список обязательств: если по
  номерам 2 и 3 записей нет, выдуманных прогонов lead там не требуется;
- там, где записи есть, лидерский зелёный результат tests обязателен: одни
  только тесты qa не заменяют проверку lead;
- неуспешные реально объявленные tests блокируют приёмку.

JSONL-фикстуры литеральны и пишутся в свой временный root.
"""

import json
import subprocess
import sys
from pathlib import Path

CHECK_GATES = Path(__file__).resolve().parents[1] / "scripts" / "check_gates.py"
TASK = "sparse-slice-task"


def write_ledger(root: Path, lines: list[dict]) -> None:
    ledger = root / ".pi" / "gates.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
        encoding="utf-8",
    )


def check(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(CHECK_GATES),
            "--mode",
            "full",
            "--task",
            TASK,
            str(root / ".pi" / "gates.jsonl"),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def report(proc: subprocess.CompletedProcess) -> str:
    return f"exit={proc.returncode}\n{proc.stdout}{proc.stderr}"


def scope_line() -> dict:
    """Единственная применимая проверка — tests."""
    return {
        "ts": "2026-12-03T09:00:00Z",
        "task": TASK,
        "slice": 0,
        "gate": "scope",
        "cmd": "true",
        "exit": 0,
        "actor": "lead",
        "note": "applicable: tests",
    }


def green_tests_row(slice_no: int, actor: str = "lead", **extra) -> dict:
    line = {
        "ts": "2026-12-03T09:00:01Z",
        "task": TASK,
        "slice": slice_no,
        "gate": "tests",
        "cmd": "pytest -q",
        "exit": 0,
        "actor": actor,
        "passed": 7,
        "failed": 0,
        "skipped": 0,
        "note": "проверки задачи",
    }
    line.update(extra)
    return line


def test_uc4s4_sparse_slices_with_lead_tests_pass(tmp_path):
    """UC-4.S4: зелёные lead tests в slice 1 и 4, записей в slice 2/3 нет — проходит."""
    write_ledger(tmp_path, [scope_line(), green_tests_row(1), green_tests_row(4)])
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        "отсутствие записей по номерам slice 2 и 3 — это не пропущенная проверка, "
        f"выдуманные прогоны lead не требуются:\n{report(proc)}"
    )


def test_uc4s4_tests_without_lead_rerun_on_slice_block(tmp_path):
    """UC-4.S4: в slice 4 tests от qa без зелёного lead tests — блокирует."""
    write_ledger(
        tmp_path,
        [scope_line(), green_tests_row(1), green_tests_row(4, actor="qa")],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        "тесты qa не заменяют независимый прогон lead для того же slice:\n"
        f"{report(proc)}"
    )
    assert "tests" in report(proc), (
        f"блокировка должна быть связана с tests:\n{report(proc)}"
    )


def test_uc4s4_failed_declared_tests_still_block(tmp_path):
    """UC-4.S4: красные tests на slice 2 блокируют приёмку."""
    write_ledger(
        tmp_path,
        [
            scope_line(),
            green_tests_row(1),
            green_tests_row(2, exit=1, passed=5, failed=2, note="две проверки красные"),
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        f"неуспешные объявленные tests должны блокировать приёмку:\n{report(proc)}"
    )
    assert "tests" in report(proc), (
        f"блокировка должна быть связана с tests:\n{report(proc)}"
    )
