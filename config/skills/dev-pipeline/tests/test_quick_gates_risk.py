"""Регрессия UC-4 в режиме quick через настоящий CLI check_gates.py.

Ожидания взяты из spec/changes/risk-based-dev-pipeline/pipeline.md UC-4.S2/S4 и
spec/rules.md R-2: coverage не блокирует приёмку ни в каком режиме, а любая другая
явно объявленная обязательная проверка блокирует, если отсутствует или неуспешна.
Режим quick не отменяет объявленные обязательства: зрелость (track) и риск (mode)
независимы (UC-1.S1), поэтому исследовательская задача с объявленными gates
подчиняется тому же правилу. Исключение — legacy quick без журнала: он не объявляет
никаких обязательств (SKILL.md Stage 0, «Quick is exempt»).
"""

import json
import subprocess
import sys
from pathlib import Path

CHECK_GATES = Path(__file__).resolve().parents[1] / "scripts" / "check_gates.py"
TASK = "risk-task"


def write_ledger(root: Path, lines: list[dict]) -> None:
    ledger = root / ".pi" / "gates.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
        encoding="utf-8",
    )


def check_quick(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(CHECK_GATES),
            "--mode",
            "quick",
            "--task",
            TASK,
            str(root / ".pi" / "gates.jsonl"),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def scope_line(applicable: str, **extra) -> dict:
    line = {
        "ts": "2026-12-01T13:00:00Z",
        "task": TASK,
        "slice": 0,
        "gate": "scope",
        "cmd": "true",
        "exit": 0,
        "actor": "lead",
        "note": f"applicable: {applicable}",
    }
    line.update(extra)
    return line


def gate_line(gate: str, exit_code: int, **extra) -> dict:
    line = {
        "ts": "2026-12-01T13:00:01Z",
        "task": TASK,
        "slice": 1,
        "gate": gate,
        "cmd": f"{gate} run",
        "exit": exit_code,
        "actor": "lead",
        "note": "",
    }
    line.update(extra)
    return line


def report(proc: subprocess.CompletedProcess) -> str:
    return f"exit={proc.returncode}\n{proc.stdout}{proc.stderr}"


def test_uc4s4_quick_declared_tests_red_blocks(tmp_path):
    """UC-4.S4: в quick красные объявленные tests блокируют, как и в Full."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests"),
            gate_line("tests", 1, passed=10, failed=2, skipped=0),
        ],
    )
    proc = check_quick(tmp_path)
    assert proc.returncode != 0, (
        f"quick не должен обходить красные объявленные tests:\n{report(proc)}"
    )
    assert "tests" in report(proc), (
        f"отчёт должен назвать заблокировавшую проверку tests:\n{report(proc)}"
    )


def test_uc4s4_quick_declared_ruff_red_blocks(tmp_path):
    """UC-4.S4: в quick красная объявленная ruff блокирует."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests, ruff"),
            gate_line("tests", 0, passed=12, failed=0, skipped=0),
            gate_line("ruff", 1),
        ],
    )
    proc = check_quick(tmp_path)
    assert proc.returncode != 0, (
        f"quick не должен обходить красную объявленную ruff:\n{report(proc)}"
    )
    assert "ruff" in report(proc), (
        f"отчёт должен назвать заблокировавшую проверку ruff:\n{report(proc)}"
    )


def test_uc4s4_quick_declared_tests_missing_blocks(tmp_path):
    """UC-4.S4: в quick отсутствие объявленных tests (журнал есть) блокирует."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests, ruff"),
            gate_line("ruff", 0),
        ],
    )
    proc = check_quick(tmp_path)
    assert proc.returncode != 0, (
        f"quick не должен обходить отсутствующие объявленные tests:\n{report(proc)}"
    )
    assert "tests" in report(proc), (
        f"отчёт должен назвать отсутствующую проверку tests:\n{report(proc)}"
    )


def test_uc4s4_quick_declared_gates_green_passes(tmp_path):
    """UC-4.S1/S4: зелёные объявленные tests+ruff проходят без coverage/mutation."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests, ruff"),
            gate_line("tests", 0, passed=12, failed=0, skipped=0),
            gate_line("ruff", 0),
        ],
    )
    proc = check_quick(tmp_path)
    assert proc.returncode == 0, (
        "незаявленные coverage и mutation не требуются в quick, объявленные "
        f"tests и ruff зелёные:\n{report(proc)}"
    )


def test_uc4s2_quick_coverage_failure_does_not_block(tmp_path):
    """UC-4.S2: неуспешный замер coverage не блокирует приёмку и в quick."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests, coverage"),
            gate_line("tests", 0, passed=12, failed=0, skipped=0),
            gate_line("coverage", 1, coverage=52.0),
        ],
    )
    proc = check_quick(tmp_path)
    assert proc.returncode == 0, (
        f"coverage не имеет порога и не блокирует приёмку в quick:\n{report(proc)}"
    )


def test_uc4s4_quick_exploration_track_declared_tests_red_blocks(tmp_path):
    """UC-1.S1 + UC-4.S4: зрелость exploration не отменяет объявленные gates."""
    write_ledger(
        tmp_path,
        [
            scope_line("tests", track="exploration"),
            gate_line("tests", 1, passed=9, failed=1, skipped=0),
        ],
    )
    proc = check_quick(tmp_path)
    assert proc.returncode != 0, (
        "исследовательская задача не обходит красные объявленные tests: риск и "
        f"зрелость независимы:\n{report(proc)}"
    )
    assert "tests" in report(proc), (
        f"отчёт должен назвать заблокировавшую проверку tests:\n{report(proc)}"
    )


def test_legacy_quick_without_ledger_passes(tmp_path):
    """Контроль: quick без журнала не объявляет обязательств и не блокируется."""
    proc = check_quick(tmp_path)
    assert proc.returncode == 0, (
        f"legacy quick без журнала остаётся допустимым:\n{report(proc)}"
    )
