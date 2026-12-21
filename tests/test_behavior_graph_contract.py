"""Independent contract checks for behavior-graph profile, models/ and approval."""

import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("gherkin")
pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "config/skills/dev-pipeline/scripts"
CLI = SCRIPTS / "scenario.py"
sys.path.insert(0, str(SCRIPTS))
scenario_spec = importlib.import_module("scenario_spec")
compile_spec = scenario_spec.compile_spec
snapshot = scenario_spec.snapshot

# Committed legacy (python) example contract and approval; models/ absent must
# preserve both (UC-2.S1).
LEGACY_CONTRACT = "b4c04fc2484e54a8acb77ba670840675e2f484b74362400c0e2c42b94c2c8586"
LEGACY_APPROVAL = "6d073843ea8df359cdea6b7a7dd84ea989850df9bed16a6cedc329c8addf531c"

MODEL_BODY = """\
INITIAL = {"balance": 10}
ACTIONS = ["ping"]
RULES = [
    {
        "id": "r1",
        "when": lambda state, action: action == "ping",
        "apply": lambda state, action: ({"ok": True}, state),
    }
]
"""

ADAPTER_BODY = """\
def create():
    return {"balance": 10}


def apply(app, action):
    if action != "ping":
        raise ValueError("unknown action")
    return {"ok": True}


def snapshot(app):
    return {"balance": app["balance"]}
"""

FAILING_ADAPTER_BODY = """\
def create():
    return {"balance": 10}


def apply(app, action):
    return {"ok": False}


def snapshot(app):
    return {"balance": app["balance"]}
"""

MODEL_ENTRY = (
    "  UC-001:\n"
    "    model: models/model.py\n"
    "    adapter: models/adapter.py\n"
    "    limits:\n"
    "      states: 10\n"
    "      transitions: 10\n"
)


def valid_config(runner="python"):
    return (
        f"runner: {runner}\n"
        "environment: local-v1\n"
        "profile: behavior-graph-v1\n"
        "models:\n" + MODEL_ENTRY
    )


def model_text(marker):
    return (
        "import pathlib\n"
        f"pathlib.Path({str(marker)!r}).write_text('model-loaded', encoding='utf-8')\n"
        + MODEL_BODY
    )


def write_config(project, text):
    (project / "spec/scenarios.yaml").write_text(text, encoding="utf-8")


def write_model_files(project, model=None, adapter=None):
    folder = project / "models"
    folder.mkdir(exist_ok=True)
    if model is not None:
        (folder / "model.py").write_text(model, encoding="utf-8")
    if adapter is not None:
        (folder / "adapter.py").write_text(adapter, encoding="utf-8")
    return folder


def marker_path(project):
    # Test-only instrumentation; verification/ is not part of the input snapshot.
    return project / "verification/model-executed.marker"


def install_valid_models(project, adapter_body=ADAPTER_BODY):
    marker = marker_path(project)
    marker.parent.mkdir(parents=True, exist_ok=True)
    return write_model_files(project, model_text(marker), adapter_body)


def marker_exists(project):
    return marker_path(project).exists()


def clear_marker(project):
    marker = marker_path(project)
    if marker.exists():
        marker.unlink()


def cli(project, *args, approval=None):
    env = os.environ.copy()
    env.pop("PI_SCENARIO_APPROVAL", None)
    if approval is not None:
        env["PI_SCENARIO_APPROVAL"] = approval
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=project,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def ok(project, *args, approval=None):
    proc = cli(project, *args, approval=approval)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout + proc.stderr


def failed(project, *args, approval=None):
    proc = cli(project, *args, approval=approval)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    return proc.stdout + proc.stderr


def expect_valid(project, config_text):
    write_config(project, config_text)
    config, cases = compile_spec()
    assert "UC-001" in {case["uc"] for case in cases.values()}
    ok(project, "validate")
    return config, cases


def expect_rejected(project, config_text):
    write_config(project, config_text)
    with pytest.raises(ValueError):
        compile_spec()
    assert cli(project, "validate").returncode != 0


def approve(project):
    ok(project, "run", "SC-001")
    ok(project, "freeze", "--existing", "SC-001=контрольная копия примера")
    return json.loads(ok(project, "review"))["sha256"]


@pytest.fixture
def project(tmp_path, monkeypatch):
    folder = tmp_path / "project"
    shutil.copytree(
        ROOT / "examples/python",
        folder,
        ignore=shutil.ignore_patterns(
            "verification", "reports", "__pycache__", ".pytest_cache", ".ruff_cache"
        ),
    )
    monkeypatch.chdir(folder)
    return folder


def test_uc2_s1_legacy_profile_keeps_contract_and_approval(project):
    assert not (project / "models").exists()
    config, cases = compile_spec()
    assert cases["SC-001"]["uc"] == "UC-001"
    version, _ = snapshot(config)
    assert version["contract"] == LEGACY_CONTRACT

    ok(project, "verify", approval=LEGACY_APPROVAL)
    manifest = json.loads(
        (project / "verification/scenario-manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["errors"] == []
    assert all(entry["status"] == "passed" for entry in manifest["scenarios"].values())
    ok(project, "drift", approval=LEGACY_APPROVAL)


def test_uc2_s2_profile_with_model_for_each_uc_validates(project):
    install_valid_models(project)
    expect_valid(project, valid_config())


def test_uc2_s2_verify_runs_declared_model(project):
    install_valid_models(project)
    write_config(project, valid_config())
    ok(project, "validate")
    approval = approve(project)
    clear_marker(project)
    ok(project, "verify", approval=approval)
    assert marker_exists(project)
    result = json.loads(
        (project / "verification/models/UC-001.json").read_text(encoding="utf-8")
    )
    assert result["status"] == "passed"


def test_uc2_s3_profile_without_model_rejected(project):
    install_valid_models(project)
    expect_valid(project, valid_config())
    for missing in (
        "runner: python\nenvironment: local-v1\nprofile: behavior-graph-v1\n",
        "runner: python\nenvironment: local-v1\nprofile: behavior-graph-v1\nmodels: {}\n",
    ):
        expect_rejected(project, missing)
        failed(project, "verify", approval=LEGACY_APPROVAL)
        manifest = project / "verification/scenario-manifest.json"
        if manifest.exists():
            assert json.loads(manifest.read_text(encoding="utf-8")).get("errors")


def test_uc2_s4_declared_model_without_profile_is_checked(project):
    install_valid_models(project, adapter_body=FAILING_ADAPTER_BODY)
    write_config(
        project,
        "runner: python\n"
        "environment: local-v1\n"
        "models:\n"
        "  UC-001:\n"
        "    model: models/model.py\n"
        "    adapter: models/adapter.py\n",
    )
    ok(project, "validate")
    approval = approve(project)
    clear_marker(project)
    failed(project, "verify", approval=approval)
    assert marker_exists(project)
    result = json.loads(
        (project / "verification/models/UC-001.json").read_text(encoding="utf-8")
    )
    assert result["status"] == "failed"


def test_uc2_s5_adding_model_requires_new_approval_before_execution(project):
    assert snapshot(compile_spec()[0])[0]["contract"] == LEGACY_CONTRACT
    install_valid_models(project)
    write_config(project, valid_config())
    ok(project, "validate")
    assert snapshot(compile_spec()[0])[0]["contract"] != LEGACY_CONTRACT

    clear_marker(project)
    failed(project, "verify", approval=LEGACY_APPROVAL)
    assert not marker_exists(project)

    approval = approve(project)
    assert approval != LEGACY_APPROVAL
    clear_marker(project)
    ok(project, "verify", approval=approval)
    assert marker_exists(project)


def test_uc2_s5_models_changes_invalidate_contract_and_approval(project):
    models = install_valid_models(project)
    config_text = valid_config()
    write_config(project, config_text)
    ok(project, "validate")
    approval = approve(project)
    baseline = snapshot(compile_spec()[0])[0]["contract"]
    model_path = models / "model.py"
    adapter_path = models / "adapter.py"
    model_original = model_path.read_text(encoding="utf-8")
    adapter_original = adapter_path.read_text(encoding="utf-8")

    def assert_invalidated():
        assert snapshot(compile_spec()[0])[0]["contract"] != baseline
        clear_marker(project)
        failed(project, "verify", approval=approval)
        assert not marker_exists(project)

    model_path.write_text(model_original + "\n# changed\n", encoding="utf-8")
    assert_invalidated()
    model_path.write_text(model_original, encoding="utf-8")

    adapter_path.write_text(adapter_original + "\n# changed\n", encoding="utf-8")
    assert_invalidated()
    adapter_path.write_text(adapter_original, encoding="utf-8")

    extra = models / "notes.txt"
    extra.write_text("extra\n", encoding="utf-8")
    assert_invalidated()
    extra.unlink()

    write_config(project, config_text.replace("states: 10", "states: 11"))
    assert_invalidated()
    write_config(project, config_text)

    assert snapshot(compile_spec()[0])[0]["contract"] == baseline


def test_uc2_s7_unknown_profile_rejected(project):
    install_valid_models(project)
    config_text = valid_config()
    expect_valid(project, config_text)
    for unknown in ("behavior-graph-v2", "graph", "1"):
        expect_rejected(
            project,
            config_text.replace("profile: behavior-graph-v1", f"profile: {unknown}"),
        )


def test_uc2_s7_unknown_fields_rejected(project):
    install_valid_models(project)
    config_text = valid_config()
    expect_valid(project, config_text)
    expect_rejected(project, config_text + "mode: strict\n")
    expect_rejected(
        project,
        config_text.replace(
            "    adapter: models/adapter.py\n",
            "    adapter: models/adapter.py\n    timeout: 5\n",
        ),
    )
    expect_rejected(
        project,
        config_text.replace(
            "      transitions: 10\n",
            "      transitions: 10\n      depth: 5\n",
        ),
    )


def test_uc2_s7_model_for_unknown_uc_rejected(project):
    install_valid_models(project)
    config_text = valid_config()
    expect_valid(project, config_text)
    with_unknown = config_text.replace(
        "      transitions: 10\n",
        "      transitions: 10\n"
        "  UC-999:\n"
        "    model: models/model.py\n"
        "    adapter: models/adapter.py\n",
    )
    expect_rejected(project, with_unknown)


def test_uc2_s7_model_paths_must_stay_inside_models(project):
    models = install_valid_models(project)
    config_text = valid_config()
    expect_valid(project, config_text)
    outside_model = project / "outside.py"
    outside_model.write_text(MODEL_BODY, encoding="utf-8")
    outside_adapter = project / "outside_adapter.py"
    outside_adapter.write_text(ADAPTER_BODY, encoding="utf-8")
    symlink = models / "escape.py"
    symlink.symlink_to(outside_model)

    def with_model(value):
        return config_text.replace(
            "model: models/model.py", f"model: {json.dumps(value)}"
        )

    def with_adapter(value):
        return config_text.replace(
            "adapter: models/adapter.py", f"adapter: {json.dumps(value)}"
        )

    for value in (
        "models/../outside.py",
        "models/nested/../../outside.py",
        str(outside_model.resolve()),
        "outside.py",
        "models/escape.py",
    ):
        expect_rejected(project, with_model(value))
    for value in (
        "models/../outside_adapter.py",
        str(outside_adapter.resolve()),
        "outside_adapter.py",
    ):
        expect_rejected(project, with_adapter(value))


def test_uc2_s7_missing_model_or_adapter_file_rejected(project):
    models = install_valid_models(project)
    config_text = valid_config()
    model_path = models / "model.py"
    adapter_path = models / "adapter.py"
    model_original = model_path.read_text(encoding="utf-8")
    adapter_original = adapter_path.read_text(encoding="utf-8")
    expect_valid(project, config_text)

    model_path.unlink()
    expect_rejected(project, config_text)
    model_path.write_text(model_original, encoding="utf-8")

    adapter_path.unlink()
    expect_rejected(project, config_text)
    adapter_path.write_text(adapter_original, encoding="utf-8")


def test_uc2_s7_malformed_models_section_rejected(project):
    install_valid_models(project)
    config_text = valid_config()
    expect_valid(project, config_text)
    expect_rejected(project, config_text.replace("    model: models/model.py\n", ""))
    expect_rejected(
        project, config_text.replace("    adapter: models/adapter.py\n", "")
    )
    expect_rejected(
        project,
        config_text.replace(
            "models:\n" + MODEL_ENTRY,
            "models: []\n",
        ),
    )
    expect_rejected(
        project,
        config_text.replace(
            "models:\n" + MODEL_ENTRY,
            "models:\n  UC-001: models/model.py\n",
        ),
    )


def test_uc2_s7_invalid_limits_rejected(project):
    install_valid_models(project)
    config_text = valid_config()
    expect_valid(project, config_text)
    for old, new in (
        ("states: 10", "states: true"),
        ("transitions: 10", "transitions: true"),
        ("states: 10", "states: 0"),
        ("transitions: 10", "transitions: 0"),
        ("transitions: 10", "transitions: -1"),
        ("states: 10", "states: 1.5"),
    ):
        expect_rejected(project, config_text.replace(old, new))


def test_uc2_s7_duplicate_yaml_keys_rejected(project):
    install_valid_models(project)
    config_text = valid_config()
    expect_valid(project, config_text)
    expect_rejected(project, config_text + "profile: behavior-graph-v1\n")
    expect_rejected(
        project,
        config_text.replace(
            MODEL_ENTRY,
            MODEL_ENTRY
            + "  UC-001:\n    model: models/model.py\n    adapter: models/adapter.py\n",
        ),
    )
    expect_rejected(
        project,
        config_text.replace(
            "    model: models/model.py\n",
            "    model: models/model.py\n    model: models/model.py\n",
        ),
    )


def test_uc3_s3_rust_profile_requires_model(project):
    install_valid_models(project)
    expect_valid(project, valid_config(runner="rust"))
    for missing in (
        "runner: rust\nenvironment: local-v1\nprofile: behavior-graph-v1\n",
        "runner: rust\nenvironment: local-v1\nprofile: behavior-graph-v1\nmodels: {}\n",
    ):
        expect_rejected(project, missing)


def test_uc2_s1_existing_models_dir_without_declarations_preserves_legacy(project):
    models = project / "models"
    models.mkdir()
    (models / "notes.txt").write_text("not declared\n", encoding="utf-8")

    config, cases = compile_spec()
    assert cases["SC-001"]["uc"] == "UC-001"
    version, _ = snapshot(config)
    assert version["contract"] == LEGACY_CONTRACT

    ok(project, "verify", approval=LEGACY_APPROVAL)
    manifest = json.loads(
        (project / "verification/scenario-manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["errors"] == []
    assert all(entry["status"] == "passed" for entry in manifest["scenarios"].values())
    ok(project, "drift", approval=LEGACY_APPROVAL)


def test_uc2_s1_undeclared_models_files_do_not_change_contract(project):
    models = project / "models"
    models.mkdir()
    assert snapshot(compile_spec()[0])[0]["contract"] == LEGACY_CONTRACT

    extra = models / "unused.py"
    extra.write_text(MODEL_BODY, encoding="utf-8")
    assert snapshot(compile_spec()[0])[0]["contract"] == LEGACY_CONTRACT

    extra.write_text(MODEL_BODY + "\n# changed\n", encoding="utf-8")
    assert snapshot(compile_spec()[0])[0]["contract"] == LEGACY_CONTRACT

    (models / "nested").mkdir()
    (models / "nested/adapter.py").write_text(ADAPTER_BODY, encoding="utf-8")
    assert snapshot(compile_spec()[0])[0]["contract"] == LEGACY_CONTRACT


def add_second_uc(project):
    balance = project / "spec/balance.md"
    balance.write_text(
        balance.read_text(encoding="utf-8") + "\n## UC-002 Второй сценарий\n"
        "- **Критичность**: major\n"
        "- **Актор**: владелец счёта\n"
        "- **Цель**: второй сценарий\n"
        "- **Гарантия успеха**: второй сценарий проходит\n"
        "- **Минимальная гарантия**: без изменений\n"
        "- **Gherkin**: SC-002\n",
        encoding="utf-8",
    )
    requirements = project / "spec/requirements.md"
    requirements.write_text(
        requirements.read_text(encoding="utf-8") + "\n## REQ-002 Второй сценарий\n",
        encoding="utf-8",
    )
    feature = project / "spec/features/balance.feature"
    feature.write_text(
        feature.read_text(encoding="utf-8") + "\n  @REQ-002 @UC-002 @SC-002\n"
        "  Scenario: Второй сценарий\n"
        "    Given на счёте десять рублей\n"
        "    When поступает пять рублей\n"
        "    Then на счёте пятнадцать рублей\n",
        encoding="utf-8",
    )


def test_uc2_s7_adapter_symlink_swap_after_validation_not_executed(project):
    models = project / "models"
    models.mkdir()
    outside_marker = project.parent / "outside-adapter-executed.marker"
    outside = project.parent / "outside_adapter.py"
    outside.write_text(
        "import pathlib\n"
        f"pathlib.Path({str(outside_marker)!r}).write_text('executed', encoding='utf-8')\n"
        + ADAPTER_BODY,
        encoding="utf-8",
    )
    inside_marker = project.parent / "inside-adapter-executed.marker"
    inside = models / "adapter_inner.py"
    inside.write_text(
        "import pathlib\n"
        f"pathlib.Path({str(inside_marker)!r}).write_text('executed', encoding='utf-8')\n"
        + ADAPTER_BODY,
        encoding="utf-8",
    )
    (models / "adapter.py").symlink_to(inside)
    (models / "model.py").write_text(
        "import pathlib\n"
        "link = pathlib.Path('models/adapter.py')\n"
        "link.unlink()\n"
        f"link.symlink_to({str(outside)!r})\n" + MODEL_BODY,
        encoding="utf-8",
    )
    write_config(project, valid_config())
    ok(project, "validate")
    approval = approve(project)

    failed(project, "verify", approval=approval)
    assert not outside_marker.exists()
    assert not inside_marker.exists()


def test_uc2_s7_model_symlink_swap_after_validation_not_executed(project):
    add_second_uc(project)
    models = project / "models"
    models.mkdir()
    outside_marker = project.parent / "outside-model-executed.marker"
    outside = project.parent / "outside_model.py"
    outside.write_text(
        "import pathlib\n"
        f"pathlib.Path({str(outside_marker)!r}).write_text('executed', encoding='utf-8')\n"
        + MODEL_BODY,
        encoding="utf-8",
    )
    inside = models / "model2_inner.py"
    inside.write_text(MODEL_BODY, encoding="utf-8")
    (models / "model2.py").symlink_to(inside)
    (models / "adapter.py").write_text(ADAPTER_BODY, encoding="utf-8")
    (models / "swapper.py").write_text(
        "import pathlib\n"
        "link = pathlib.Path('models/model2.py')\n"
        "link.unlink()\n"
        f"link.symlink_to({str(outside)!r})\n" + MODEL_BODY,
        encoding="utf-8",
    )
    write_config(
        project,
        "runner: python\n"
        "environment: local-v1\n"
        "profile: behavior-graph-v1\n"
        "models:\n"
        "  UC-001:\n"
        "    model: models/swapper.py\n"
        "    adapter: models/adapter.py\n"
        "  UC-002:\n"
        "    model: models/model2.py\n"
        "    adapter: models/adapter.py\n",
    )
    ok(project, "validate")
    for sid in ("SC-001", "SC-002"):
        ok(project, "run", sid)
    ok(
        project,
        "freeze",
        "--existing",
        "SC-001=контрольная копия примера",
        "--existing",
        "SC-002=контрольная копия примера",
    )
    approval = json.loads(ok(project, "review"))["sha256"]

    failed(project, "verify", approval=approval)
    assert not outside_marker.exists()
