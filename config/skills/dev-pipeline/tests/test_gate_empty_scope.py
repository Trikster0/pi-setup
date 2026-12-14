"""UC-4.S5 / D-5 через настоящий CLI check_gates.py.

Оракул: сценарий UC-4.S5 в spec/changes/risk-based-dev-pipeline/pipeline.md и
решение D-5 в decisions.md — если в scope объявлен только необязательный
coverage, проверка сообщает предупреждение об отсутствии обязательных гейтов,
но не блокирует приёмку; красная объявленная обязательная проверка (не coverage)
продолжает блокировать.

Фикстуры — литеральные строки JSONL в форме журнала Stage 6 из SKILL.md, каждая
пишется в свой временный root, поэтому тесты не зависят от рабочего журнала.
"""

import json
import subprocess
import sys
from pathlib import Path

CHECK_GATES = Path(__file__).resolve().parents[1] / "scripts" / "check_gates.py"
TASK = "empty-scope-task"


def write_ledger(root: Path, lines: list[dict]) -> Path:
    ledger = root / ".pi" / "gates.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines),
        encoding="utf-8",
    )
    return ledger


def check(root: Path, ledger: Path, mode: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(CHECK_GATES),
            "--mode",
            mode,
            "--task",
            TASK,
            str(ledger),
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def output(proc: subprocess.CompletedProcess) -> str:
    return f"exit={proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"


def warning_lines(proc: subprocess.CompletedProcess) -> list[str]:
    lines = f"{proc.stdout}\n{proc.stderr}".splitlines()
    return [line for line in lines if line.strip().upper().startswith("WARN")]


def test_uc4s5_coverage_only_scope_passes_with_missing_gates_warning(tmp_path):
    """UC-4.S5: Standard/Full со scope «только coverage» — exit 0 и WARN о гейтах."""
    ledger = write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T10:00:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: coverage",
            },
            {
                "ts": "2026-12-01T10:00:01Z",
                "task": TASK,
                "slice": 1,
                "gate": "coverage",
                "cmd": "coverage report",
                "exit": 0,
                "actor": "lead",
                "coverage": 42.0,
                "note": "единственный объявленный гейт — необязательная метрика",
            },
        ],
    )

    for mode in ("standard", "full"):
        proc = check(tmp_path, ledger, mode)
        assert proc.returncode == 0, (
            f"{mode}: scope только с coverage не должен блокировать приёмку:\n{output(proc)}"
        )
        gate_warnings = [
            line
            for line in warning_lines(proc)
            if "gate" in line.lower() and "source-identity" not in line.lower()
        ]
        assert gate_warnings, (
            f"{mode}: ожидалось предупреждение об отсутствии обязательных гейтов "
            f"(D-5: предупредить, но не блокировать):\n{output(proc)}"
        )


def test_uc4s5_red_declared_tests_still_block(tmp_path):
    """Контроль UC-4.S5: красная объявленная проверка, отличная от coverage, блокирует."""
    ledger = write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T10:10:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, coverage",
            },
            {
                "ts": "2026-12-01T10:10:01Z",
                "task": TASK,
                "slice": 1,
                "gate": "tests",
                "cmd": "pytest -q",
                "exit": 1,
                "actor": "lead",
                "passed": 10,
                "failed": 2,
                "note": "две проверки красные",
            },
            {
                "ts": "2026-12-01T10:10:02Z",
                "task": TASK,
                "slice": 1,
                "gate": "coverage",
                "cmd": "coverage report",
                "exit": 0,
                "actor": "lead",
                "coverage": 88.0,
                "note": "coverage высокий, но он необязателен",
            },
        ],
    )

    for mode in ("standard", "full"):
        proc = check(tmp_path, ledger, mode)
        assert proc.returncode != 0, (
            f"{mode}: красные объявленные tests должны блокировать приёмку "
            f"даже при объявленном coverage:\n{output(proc)}"
        )
        assert "tests" in f"{proc.stdout}{proc.stderr}", (
            f"{mode}: отчёт должен назвать заблокировавшую проверку tests:\n{output(proc)}"
        )
