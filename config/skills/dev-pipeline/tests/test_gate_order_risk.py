"""Хронология повторных записей одной проверки в журнале UC-4.S4.

Ожидаемые коды возврата выведены из spec/changes/risk-based-dev-pipeline/pipeline.md
(UC-4.S4) и spec/rules.md R-2: неуспешная явно объявленная проверка блокирует
приёмку, но повторный успешный результат той же проверки снимает блокировку.
У run_gate.py секундная точность ts, поэтому записи одной проверки могут иметь
одинаковый ts; тогда порядок определяется физическим порядком строк журнала —
действует последняя запись. JSONL-фикстуры литеральны и пишутся в свой
временный root, рабочий журнал репозитория не используется.
"""

import json
import subprocess
import sys
from pathlib import Path

CHECK_GATES = Path(__file__).resolve().parents[1] / "scripts" / "check_gates.py"
TASK = "risk-order-task"
SAME_TS = "2026-12-02T09:00:00Z"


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


def scope_line(applicable: str) -> dict:
    """Объявление применимых проверок: только та проверка, что есть в фикстуре."""
    return {
        "ts": "2026-12-02T08:59:59Z",
        "task": TASK,
        "slice": 0,
        "gate": "scope",
        "cmd": "true",
        "exit": 0,
        "actor": "lead",
        "note": f"applicable: {applicable}",
    }


def test_uc4s4_same_ts_later_green_tests_supersedes_red(tmp_path):
    """UC-4.S4: при равном ts последняя по журналу зелёная tests снимает красную."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests"),
            # Физически раньше: красный прогон той же проверки, тот же ts.
            {
                "ts": SAME_TS,
                "task": TASK,
                "slice": 1,
                "gate": "tests",
                "cmd": "pytest -q",
                "exit": 1,
                "actor": "lead",
                "passed": 10,
                "failed": 2,
                "skipped": 0,
                "note": "первый прогон красный",
            },
            # Физически позже: свежий зелёный прогон, seconds-точность ts совпала.
            {
                "ts": SAME_TS,
                "task": TASK,
                "slice": 1,
                "gate": "tests",
                "cmd": "pytest -q",
                "exit": 0,
                "actor": "lead",
                "passed": 12,
                "failed": 0,
                "skipped": 0,
                "note": "повторный прогон зелёный",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        "при равном ts зелёная запись tests, записанная позже красной, должна "
        f"снимать блокировку приёмки:\n{report(proc)}"
    )


def test_uc4s4_same_ts_later_red_tests_blocks(tmp_path):
    """UC-4.S4: при равном ts последняя по журналу красная tests блокирует."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests"),
            # Физически раньше: зелёный прогон.
            {
                "ts": SAME_TS,
                "task": TASK,
                "slice": 1,
                "gate": "tests",
                "cmd": "pytest -q",
                "exit": 0,
                "actor": "lead",
                "passed": 12,
                "failed": 0,
                "skipped": 0,
                "note": "первый прогон зелёный",
            },
            # Физически позже: свежий красный прогон с тем же ts.
            {
                "ts": SAME_TS,
                "task": TASK,
                "slice": 1,
                "gate": "tests",
                "cmd": "pytest -q",
                "exit": 1,
                "actor": "lead",
                "passed": 10,
                "failed": 2,
                "skipped": 0,
                "note": "повторный прогон красный",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        "при равном ts красная запись tests, записанная позже зелёной, должна "
        f"блокировать приёмку:\n{report(proc)}"
    )
    assert "tests" in report(proc), (
        f"отчёт должен назвать заблокировавшую проверку tests:\n{report(proc)}"
    )


def test_uc4s4_same_ts_later_green_ruff_supersedes_red(tmp_path):
    """UC-4.S4: то же правило хронологии для ruff от worker."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests, ruff"),
            # tests от lead по slice зелёные: единственная причина блокировки — ruff.
            {
                "ts": "2026-12-02T08:59:58Z",
                "task": TASK,
                "slice": 1,
                "gate": "tests",
                "cmd": "pytest -q",
                "exit": 0,
                "actor": "lead",
                "passed": 12,
                "failed": 0,
                "skipped": 0,
                "note": "юнит-проверки зелёные",
            },
            {
                "ts": SAME_TS,
                "task": TASK,
                "slice": 1,
                "gate": "ruff",
                "cmd": "ruff check .",
                "exit": 1,
                "actor": "worker",
                "note": "найдены нарушения",
            },
            {
                "ts": SAME_TS,
                "task": TASK,
                "slice": 1,
                "gate": "ruff",
                "cmd": "ruff check .",
                "exit": 0,
                "actor": "worker",
                "note": "нарушения исправлены, повторная проверка чистая",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        "при равном ts зелёная запись ruff, записанная позже красной, должна "
        f"снимать блокировку приёмки:\n{report(proc)}"
    )
