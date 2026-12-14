"""Политика машинных проверок UC-4 через настоящий CLI check_gates.py.

Ожидаемые коды возврата взяты из spec/changes/risk-based-dev-pipeline/pipeline.md
(UC-4.S1-S4) и spec/rules.md R-2, а не из поведения скрипта. JSONL-фикстуры —
литеральные строки журнала в форме Stage 6 из SKILL.md; каждая пишется в свой
временный root, поэтому тесты не зависят от рабочего журнала репозитория.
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


def test_uc4s1_full_without_coverage_and_mutation_metrics_passes(tmp_path):
    """UC-4.S1: Full без записей coverage/mutation/smoke, объявленные tests зелёные."""
    write_ledger(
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
                "note": "applicable: tests",
            },
            {
                "ts": "2026-12-01T10:00:01Z",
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
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        "отсутствие незаявленных coverage/mutation/smoke не должно блокировать "
        f"приёмку Full:\n{report(proc)}"
    )


def test_uc4s2_declared_coverage_never_logged_does_not_block(tmp_path):
    """UC-4.S2: coverage объявлен применимым, но замера нет — порога нет, не блокирует."""
    write_ledger(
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
                "exit": 0,
                "actor": "lead",
                "passed": 12,
                "failed": 0,
                "skipped": 0,
                "note": "юнит-проверки зелёные",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        "объявленный coverage без замера не должен блокировать приёмку:\n"
        f"{report(proc)}"
    )


def test_uc4s2_low_coverage_does_not_block(tmp_path):
    """UC-4.S2: низкий coverage не имеет порога и не блокирует приёмку."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T10:20:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, coverage",
            },
            {
                "ts": "2026-12-01T10:20:01Z",
                "task": TASK,
                "slice": 1,
                "gate": "tests",
                "cmd": "pytest -q",
                "exit": 0,
                "actor": "lead",
                "passed": 12,
                "failed": 0,
                "skipped": 0,
                "coverage": 6.5,
                "note": "юнит-проверки зелёные",
            },
            {
                "ts": "2026-12-01T10:20:02Z",
                "task": TASK,
                "slice": 1,
                "gate": "coverage",
                "cmd": "coverage report",
                "exit": 0,
                "actor": "lead",
                "coverage": 6.5,
                "note": "измерение выполнено",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        f"coverage 6.5% не должен блокировать приёмку (порога нет):\n{report(proc)}"
    )


def test_uc4s2_failed_coverage_gate_does_not_block(tmp_path):
    """UC-4.S2: неуспешный замер coverage не блокирует приёмку."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T10:30:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, coverage",
            },
            {
                "ts": "2026-12-01T10:30:01Z",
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
                "ts": "2026-12-01T10:30:02Z",
                "task": TASK,
                "slice": 1,
                "gate": "coverage",
                "cmd": "coverage report",
                "exit": 1,
                "actor": "lead",
                "coverage": 52.0,
                "note": "замер coverage завершился ошибкой",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        "ошибка самого замера coverage не должна блокировать приёмку:\n"
        f"{report(proc)}"
    )


def test_uc4s2_failed_declared_tests_still_block(tmp_path):
    """UC-4.S2: ошибка отдельно объявленных tests продолжает блокировать."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T10:40:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests",
            },
            {
                "ts": "2026-12-01T10:40:01Z",
                "task": TASK,
                "slice": 1,
                "gate": "tests",
                "cmd": "pytest -q",
                "exit": 1,
                "actor": "lead",
                "passed": 10,
                "failed": 2,
                "skipped": 0,
                "note": "две проверки красные",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        f"красные объявленные tests должны блокировать приёмку:\n{report(proc)}"
    )
    assert "tests" in report(proc), (
        f"отчёт должен назвать заблокировавшую проверку tests:\n{report(proc)}"
    )


def test_uc4s3_declared_mutation_missing_blocks(tmp_path):
    """UC-4.S3: mutation объявлен применимым, записей нет — блокирует."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T11:00:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, mutation",
            },
            {
                "ts": "2026-12-01T11:00:01Z",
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
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        f"отсутствие объявленного mutation должно блокировать приёмку:\n{report(proc)}"
    )
    assert "mutation" in report(proc), (
        f"блокировка должна быть связана с mutation:\n{report(proc)}"
    )


def test_uc4s3_declared_mutation_only_slice_positive_blocks(tmp_path):
    """UC-4.S3: зелёная запись только slice>0 не заменяет итоговый slice=0."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T11:10:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, mutation",
            },
            {
                "ts": "2026-12-01T11:10:01Z",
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
                "ts": "2026-12-01T11:10:02Z",
                "task": TASK,
                "slice": 1,
                "gate": "mutation",
                "cmd": "mutmut run",
                "exit": 0,
                "actor": "lead",
                "note": "промежуточный запуск по одному UC",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        "итоговая запись mutation slice=0 обязательна, зелёной slice=1 недостаточно:"
        f"\n{report(proc)}"
    )
    assert "mutation" in report(proc), (
        f"блокировка должна быть связана с mutation:\n{report(proc)}"
    )


def test_uc4s3_declared_mutation_failed_final_blocks(tmp_path):
    """UC-4.S3: неуспешный итоговый (slice=0) запуск mutation блокирует."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T11:20:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, mutation",
            },
            {
                "ts": "2026-12-01T11:20:01Z",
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
                "ts": "2026-12-01T11:20:02Z",
                "task": TASK,
                "slice": 0,
                "gate": "mutation",
                "cmd": "mutmut run",
                "exit": 1,
                "actor": "lead",
                "note": "остались выжившие мутанты",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        f"красный итоговый mutation должен блокировать приёмку:\n{report(proc)}"
    )
    assert "mutation" in report(proc), (
        f"блокировка должна быть связана с mutation:\n{report(proc)}"
    )


def test_uc4s3_declared_mutation_green_final_passes(tmp_path):
    """UC-4.S3: успешный итоговый (slice=0) запуск mutation снимает ограничение."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T11:30:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, mutation",
            },
            {
                "ts": "2026-12-01T11:30:01Z",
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
                "ts": "2026-12-01T11:30:02Z",
                "task": TASK,
                "slice": 0,
                "gate": "mutation",
                "cmd": "mutmut run",
                "exit": 0,
                "actor": "lead",
                "note": "мутанты разобраны",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        f"зелёный итоговый mutation не должен блокировать приёмку:\n{report(proc)}"
    )


def test_uc4s4_declared_gate_missing_blocks(tmp_path):
    """UC-4.S4: объявленная обязательная проверка ruff отсутствует — блокирует."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T12:00:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, ruff",
            },
            {
                "ts": "2026-12-01T12:00:01Z",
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
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        f"отсутствие объявленной проверки ruff должно блокировать:\n{report(proc)}"
    )
    assert "ruff" in report(proc), (
        f"отчёт должен назвать отсутствующую проверку ruff:\n{report(proc)}"
    )


def test_uc4s4_declared_gate_failed_blocks(tmp_path):
    """UC-4.S4: объявленная обязательная проверка ruff красная — блокирует."""
    write_ledger(
        tmp_path,
        [
            {
                "ts": "2026-12-01T12:10:00Z",
                "task": TASK,
                "slice": 0,
                "gate": "scope",
                "cmd": "true",
                "exit": 0,
                "actor": "lead",
                "note": "applicable: tests, ruff",
            },
            {
                "ts": "2026-12-01T12:10:01Z",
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
                "ts": "2026-12-01T12:10:02Z",
                "task": TASK,
                "slice": 1,
                "gate": "ruff",
                "cmd": "ruff check .",
                "exit": 1,
                "actor": "lead",
                "note": "найдены нарушения",
            },
        ],
    )
    proc = check(tmp_path)
    assert proc.returncode != 0, (
        f"красная объявленная проверка ruff должна блокировать:\n{report(proc)}"
    )
    assert "ruff" in report(proc), (
        f"отчёт должен назвать заблокировавшую проверку ruff:\n{report(proc)}"
    )
