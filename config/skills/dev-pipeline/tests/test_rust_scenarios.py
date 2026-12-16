"""Run with PI_TEST_RUST=1 after Cargo has fetched the example's locked dependencies."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
CLI = ROOT / "config/skills/dev-pipeline/scripts/scenario.py"


@pytest.mark.skipif(
    os.environ.get("PI_TEST_RUST") != "1", reason="optional Cargo integration"
)
def test_real_rust_event_count(tmp_path):
    project = tmp_path / "app"
    shutil.copytree(
        ROOT / "examples/rust",
        project,
        ignore=shutil.ignore_patterns("verification", "reports", "target"),
    )
    path = project / "tests/scenarios/main.rs"
    original = path.read_text()
    action = "account.balance = scenario_example::deposit(account.balance, 5);"
    assert action in original
    for count, replacement in [
        (1, action),
        (2, "let _ = scenario_example::deposit(account.balance, 5);\n" + action),
        (0, "account.balance += 5;"),
    ]:
        path.write_text(original.replace(action, replacement))
        run = subprocess.run(
            [sys.executable, str(CLI), "run", "SC-001"],
            cwd=project,
            capture_output=True,
            text=True,
        )
        assert run.returncode == (0 if count == 1 else 1), run.stdout + run.stderr
        trace = json.loads((project / "verification/traces/SC-001.json").read_text())
        operations = [s for s in trace["spans"] if s["kind"] == "operation"]
        assert len(operations) == count
        assert all(s["status"] == "passed" for s in trace["steps"])
        if count != 1:
            assert "INV-001" in run.stdout
        else:
            assert operations[0]["trace_id"] == trace["trace_id"]
            assert trace["calls"][0][:2] == ["src/lib.rs", "deposit"]
            assert (
                "Пополнение" in (project / "reports/execution/SC-001.mmd").read_text()
            )
