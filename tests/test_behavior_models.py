"""Finite BFS oracle checks; application expectations are explicit, not generated."""

import importlib
import json
import os
import shutil
import sys

import pytest
from test_behavior_graph_contract import (
    ROOT,
    SCRIPTS,
    approve,
    cli,
    install_valid_models,
    ok,
    valid_config,
    write_config,
)

sys.path.insert(0, str(SCRIPTS))
check_model = importlib.import_module("scenario_models").check_model
pytest_plugins = ["test_behavior_graph_contract"]

MODEL = """INITIAL = 0
ACTIONS = ["inc", "reset"]
RULES = [
    {"id": "increment", "when": lambda s,a: s == 0 and a == "inc", "apply": lambda s,a: (1, 1)},
    {"id": "full", "when": lambda s,a: s == 1 and a == "inc", "apply": lambda s,a: (False, s)},
    {"id": "reset", "when": lambda s,a: a == "reset", "apply": lambda s,a: (True, 0)},
]
"""
ADAPTER = """def create():
    return [0]
def apply(app, action):
    if action == "reset":
        app[0] = 0
        return True
    if app[0] == 1:
        return False
    app[0] = 1
    return 1
def snapshot(app):
    return app[0]
"""


def entry_at(folder, model=MODEL, adapter=ADAPTER, **extra):
    folder.mkdir(exist_ok=True)
    (folder / "model.py").write_text(model, encoding="utf-8")
    (folder / "adapter.py").write_text(adapter, encoding="utf-8")
    return {
        "model": os.path.relpath(folder / "model.py"),
        "adapter": os.path.relpath(folder / "adapter.py"),
        **extra,
    }


def test_uc1_s1_bfs_covers_every_pair_once_with_fresh_replay(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    log = tmp_path / "histories.jsonl"
    adapter = ADAPTER.replace("return [0]", "return [0, []]").replace(
        '    if action == "reset":',
        f'    app[1].append(action)\n    with open({str(log)!r}, "a") as f:\n'
        '        import json\n        f.write(json.dumps(app[1]) + "\\n")\n'
        '    if action == "reset":',
    )
    result = check_model(entry_at(tmp_path / "models", adapter=adapter))
    assert result == {
        "status": "passed",
        "states": 2,
        "transitions": 4,
        "rules": 3,
        "errors": [],
    }
    # BFS action order; each edge is replayed from create(), not an old app instance.
    assert [json.loads(line) for line in log.read_text().splitlines()] == [
        ["inc"],
        ["reset"],
        ["inc"],
        ["inc", "inc"],
        ["inc"],
        ["inc", "reset"],
    ]


@pytest.mark.parametrize(
    "kind,adapter,path,expected,actual",
    [
        (
            "answer",
            ADAPTER.replace("return 1", "return 2"),
            ["inc"],
            {"answer": 1, "snapshot": 1},
            {"answer": 2, "snapshot": 1},
        ),
        (
            "snapshot",
            ADAPTER.replace("return app[0]", "return 9 if app[0] == 1 else 0"),
            ["inc"],
            {"answer": 1, "snapshot": 1},
            {"answer": 1, "snapshot": 9},
        ),
        (
            "initial",
            ADAPTER.replace("return [0]", "return [9]"),
            [],
            {"snapshot": 0},
            {"snapshot": 9},
        ),
    ],
)
def test_uc1_s2_s3_s7_counterexample_is_reproducible(
    tmp_path, monkeypatch, kind, adapter, path, expected, actual
):
    """UC-1.S2 answer, UC-1.S3 snapshot, UC-1.S7 initial snapshot."""
    monkeypatch.chdir(tmp_path)
    entry = entry_at(tmp_path / "models", adapter=adapter)
    first = check_model(entry)
    assert first == check_model(entry)
    assert first["status"] == "failed"
    assert first["counterexample"] == {
        "path": path,
        "step": len(path),
        "expected": expected,
        "actual": actual,
    }


@pytest.mark.parametrize(
    "model,kind,ids",
    [
        (MODEL.replace('s == 0 and a == "inc"', "False"), "gap", []),
        (
            MODEL.replace('s == 0 and a == "inc"', "True"),
            "overlap",
            ["increment", "reset"],
        ),
        (
            MODEL.replace(
                "\n]\n",
                '\n    {"id":"dead", "when":lambda s,a:False, "apply":lambda s,a:(0,s)},\n]\n',
            ),
            "unreachable",
            ["dead"],
        ),
    ],
)
def test_uc1_s4_model_defects(tmp_path, monkeypatch, model, kind, ids):
    monkeypatch.chdir(tmp_path)
    result = check_model(entry_at(tmp_path / "models", model=model))
    assert result["status"] == "failed"
    assert kind in result["errors"][0]
    assert result["counterexample"]["rule_ids"] == ids
    if kind != "unreachable":
        assert (
            "state" in result["counterexample"] and "action" in result["counterexample"]
        )
    else:
        assert "ни на одной достижимой паре" in result["errors"][0]
        assert "state" not in result["counterexample"]
        assert "action" not in result["counterexample"]


@pytest.mark.parametrize("limits", [{"states": 1}, {"transitions": 3}])
def test_uc1_s5_limits_fail_not_truncate(tmp_path, monkeypatch, limits):
    monkeypatch.chdir(tmp_path)
    result = check_model(entry_at(tmp_path / "models", limits=limits))
    assert result["status"] == "failed"
    assert "предел" in result["errors"][0]
    assert result["counterexample"]["path"]


@pytest.mark.parametrize(
    "model,adapter",
    [
        (MODEL.replace("INITIAL = 0", "INITIAL = float('nan')"), ADAPTER),
        (MODEL.replace("INITIAL = 0", "INITIAL = {1: 'bad'}"), ADAPTER),
        (MODEL.replace("INITIAL = 0", "INITIAL = (0,)"), ADAPTER),
        (MODEL.replace("(1, 1)", "(set(), 1)"), ADAPTER),
        (MODEL.replace("(1, 1)", "(1, 2, 3)"), ADAPTER),
        (MODEL.replace('s == 0 and a == "inc"', "1"), ADAPTER),
        (MODEL.replace('"full"', '"increment"'), ADAPTER),
        ("syntax error !", ADAPTER),
        (MODEL, "raise RuntimeError('adapter failed')"),
        (MODEL, ADAPTER.replace("def snapshot", "def missing")),
        (MODEL, ADAPTER.replace("return 1", "raise RuntimeError('apply failed')")),
        (MODEL, ADAPTER.replace("return app[0]", "return float('inf')")),
    ],
)
def test_uc1_s6_protocol_load_json_and_execution_fail_closed(
    tmp_path, monkeypatch, model, adapter
):
    monkeypatch.chdir(tmp_path)
    result = check_model(entry_at(tmp_path / "models", model, adapter))
    assert result["status"] == "failed"
    assert result["errors"] and "counterexample" in result
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    "model,adapter,exit_code",
    [
        (MODEL, ADAPTER, 0),
        (MODEL, ADAPTER.replace("return 1", "return 2"), 1),
        (MODEL, ADAPTER.replace("return app[0]", "return 9 if app[0] == 1 else 0"), 1),
        (MODEL, ADAPTER.replace("return [0]", "return [9]"), 1),
        (MODEL.replace('s == 0 and a == "inc"', "False"), ADAPTER, 1),
        (MODEL.replace('s == 0 and a == "inc"', "True"), ADAPTER, 1),
        (
            MODEL.replace(
                "\n]\n",
                '\n    {"id":"dead", "when":lambda s,a:False, "apply":lambda s,a:(0,s)},\n]\n',
            ),
            ADAPTER,
            1,
        ),
        (MODEL, "raise RuntimeError('broken adapter')", 1),
    ],
)
def test_uc1_cli_verify_status_and_report(project, model, adapter, exit_code):
    entry_at(project / "models", model, adapter)
    write_config(project, valid_config())
    approval = approve(project)
    proc = cli(project, "verify", approval=approval)
    assert proc.returncode == exit_code, proc.stdout + proc.stderr
    report = json.loads((project / "verification/models/UC-001.json").read_text())
    assert report["status"] == ("passed" if exit_code == 0 else "failed")
    manifest = json.loads((project / "verification/scenario-manifest.json").read_text())
    assert manifest["models"]["UC-001"]["run"] == report
    assert bool(manifest["errors"]) == bool(exit_code)


@pytest.mark.parametrize("limit", ["states: 1", "transitions: 3"])
def test_uc1_s5_cli_verify_rejects_exceeded_limit(project, limit):
    entry_at(project / "models")
    field = limit.split(":")[0]
    write_config(project, valid_config().replace(f"{field}: 10", limit))
    approval = approve(project)
    proc = cli(project, "verify", approval=approval)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    result = json.loads((project / "verification/models/UC-001.json").read_text())
    assert result["status"] == "failed" and "предел" in result["errors"][0]


def test_uc2_s6_drift_missing_stale_failed_and_html(project):
    install_valid_models(project)
    write_config(project, valid_config())
    approval = approve(project)
    ok(project, "verify", approval=approval)
    path = project / "verification/models/UC-001.json"
    baseline = json.loads(path.read_text())
    variants = [
        None,
        {**baseline, "version": {}},
        {
            **baseline,
            "status": "failed",
            "errors": ["mismatch"],
            "counterexample": {"path": ["ping"], "step": 1},
        },
    ]
    for variant, status in zip(variants, ["missing", "stale", "failed"], strict=True):
        if variant is None:
            path.unlink()
        else:
            path.write_text(json.dumps(variant), encoding="utf-8")
        proc = cli(project, "drift", approval=approval)
        assert proc.returncode == 1, proc.stdout + proc.stderr
        manifest = json.loads(
            (project / "verification/scenario-manifest.json").read_text()
        )
        consistency = json.loads(
            (project / "reports/consistency-report.json").read_text()
        )
        assert manifest["models"]["UC-001"]["status"] == status
        assert consistency["models"] == manifest["models"]
        html = (project / "reports/scenario-report.html").read_text()
        assert '"models"' in html and f'"status": "{status}"' in html
        assert "Граф поведения" in html
        if status == "failed":
            assert '"counterexample"' in html and '"ping"' in html
    ok(
        project, "verify", approval=approval
    )  # verify repairs missing/stale results by re-running.


@pytest.mark.skipif(os.environ.get("PI_TEST_RUST") != "1", reason="explicit Rust gate")
def test_uc3_s1_s2_real_rust_match_and_mismatch(tmp_path, monkeypatch):
    """UC-3.S1 real Rust agrees; UC-3.S2 altered real Rust yields a counterexample."""
    folder = tmp_path / "rust"
    shutil.copytree(
        ROOT / "examples/rust",
        folder,
        ignore=shutil.ignore_patterns(
            "verification", "reports", "target", "__pycache__"
        ),
    )
    monkeypatch.chdir(folder)
    approval = approve(folder)
    ok(folder, "verify", approval=approval)
    result_path = folder / "verification/models/UC-001.json"
    result = json.loads(result_path.read_text())
    assert result["status"] == "passed"
    assert (result["states"], result["transitions"]) == (2, 4)
    lib = folder / "src/lib.rs"
    lib.write_text(lib.read_text().replace("balance + amount", "balance + amount + 1"))
    proc = cli(folder, "verify", approval=approval)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    result = json.loads(result_path.read_text())
    assert result["status"] == "failed", proc.stdout + proc.stderr
    assert result["counterexample"] == {
        "path": ["deposit"],
        "step": 1,
        "expected": {"answer": 15, "snapshot": 15},
        "actual": {"answer": 16, "snapshot": 16},
    }
