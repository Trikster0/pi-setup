"""Exercise legacy compatibility and the risk-based pipeline end to end."""

import subprocess
from pathlib import Path

SMOKE = Path(__file__).resolve().parents[1] / "scripts" / "smoke_e2e.sh"


def test_uc6s2_pipeline_smoke():
    result = subprocess.run(
        ["bash", str(SMOKE)], capture_output=True, text=True, check=False
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "FAIL=0" in output
    assert "exploration инициализирован" in output
    assert "объявленный mutation успешно выполнен" in output
    assert "spec_merge применил дельту" in output
