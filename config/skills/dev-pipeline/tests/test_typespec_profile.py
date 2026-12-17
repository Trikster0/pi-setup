"""Exercise the actual CLI with separate synthetic, never production approvals."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = ROOT / "config/skills/dev-pipeline/scripts"
EXAMPLE = ROOT / "examples/typespec-codegen"
CLI = SCRIPTS / "scenario.py"
STATE = Path(".pi/pipeline-state.json")
LOCK = Path("spec/scenarios.lock.json")
RECEIPT = Path("generated/email_pilot_client/models/receipt.py")
PASS = Path("verification/contract-accepted.json")
BASE = Path("verification/baseline.json")
APP_IDS = ("SC-401", "SC-402", "SC-403")


def clean_env(monkeypatch):
    for key in (
        "OTEL_TRACES_SAMPLER_ARG",
        "OTEL_TRACES_SAMPLER",
        "PI_SCENARIO_APPROVAL",
        "PI_TYPESPEC_RELEASE",
        "PI_TYPESPEC_BASELINE",
        "PI_TYPESPEC_BASELINE_SHA256",
        "PYTHONPATH",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")


def cli(*args, code=0):
    result = subprocess.run(
        [sys.executable, "-B", CLI, *args],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert result.returncode == code, result.stdout + result.stderr
    return result.stdout + result.stderr


def read(p):
    return json.loads(p.read_bytes())


def rewrite(path, old, new):
    before = path.read_text(encoding="utf-8")
    assert before.count(old) == 1, (path, old)
    path.write_text(before.replace(old, new), encoding="utf-8")
    return before


def test_legacy_inventory_runs_without_typespec_toolchain(tmp_path, monkeypatch):
    clean_env(monkeypatch)
    copy = tmp_path / "inventory"
    shutil.copytree(
        ROOT / "examples/inventory",
        copy,
        ignore=shutil.ignore_patterns(
            "reports", "verification", "__pycache__", ".pytest_cache"
        ),
    )
    monkeypatch.chdir(copy)
    runtime = tmp_path / "nothing-on-path"
    runtime.mkdir()
    (runtime / "sitecustomize.py").write_text("""
import sys
class BlockTypeSpec:
    def find_spec(self, fullname, *_):
        if fullname.partition(".")[0] in {"openapi_core", "openapi_python_client", "httpx2"}:
            raise ImportError("TypeSpec tooling intentionally unavailable")
sys.meta_path.insert(0, BlockTypeSpec())
""")
    monkeypatch.setenv("PATH", str(runtime))
    monkeypatch.setenv("PYTHONPATH", str(runtime))
    monkeypatch.setenv(
        "PI_SCENARIO_APPROVAL",
        (ROOT / "examples/approvals/inventory.sha256").read_text().strip(),
    )
    metrics = cli("verify")
    assert '"passed": 6' in metrics and '"confirmed_invariants": 5' in metrics
    assert '"drift": 0' in cli("drift")
    assert "contracts" not in read(Path("reports/consistency-report.json"))


@pytest.fixture
def project(tmp_path, monkeypatch):
    pytest.importorskip("openapi_core")
    if not (
        SCRIPTS / "typespec-tools/node_modules/@typespec/compiler/package.json"
    ).exists():
        pytest.skip("optional TypeSpec toolchain not installed")
    clean_env(monkeypatch)
    monkeypatch.setenv("PI_TYPESPEC_RELEASE", "first-release")
    copy = tmp_path / "example"
    shutil.copytree(
        EXAMPLE,
        copy,
        ignore=shutil.ignore_patterns(
            ".venv",
            "node_modules",
            ".pi",
            "reports",
            "verification",
            "__pycache__",
            ".pytest_cache",
            ".ruff_cache",
        ),
    )
    monkeypatch.chdir(copy)
    return copy


def state(stage, sha=None):
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(
        json.dumps(
            {
                "task": "fixture",
                "stage": stage,
                "scenarioApproval": sha,
                "updated_at": stage,
            }
        )
    )


def pi(*args, code=0):
    return cli(*args, "--change", "fixture", "--pi", code=code)


def existing(*ids):
    return [
        arg
        for sid in ids
        for arg in ("--existing", f"{sid}=Независимый синтетический SQL/HTTP пример")
    ]


def freeze_fixture(*original):
    pi("freeze", *existing(*original))
    reviewed = json.loads(pi("review"))
    assert reviewed["sha256"] == hashlib.sha256(LOCK.read_bytes()).hexdigest()
    return reviewed


def test_first_release_pi_lifecycle_red_to_green_and_drift(project):
    state("architecture")
    # Change bytes in a real local import without changing its semantics.
    source = Path("spec/contracts/main.tsp")
    text = source.read_text(encoding="utf-8")
    start = text.index("model Email {")
    stop = text.index("\n}\n", start) + len("\n}\n")
    imported = source.with_name("email.tsp")
    imported.write_text("namespace EmailPilot;\n" + text[start:stop])
    source.write_text('import "./email.tsp";\n' + text[:start] + text[stop:])
    shutil.rmtree("generated")
    service = Path("service.py")
    normal = rewrite(
        service,
        "            task_id = current[1]",
        """            task_id = current[1]
            connection.execute("INSERT INTO tasks VALUES (?, ?)", (uuid4().hex, tenant))""",
    )
    assert "receiveEmail" in pi("validate")
    assert '"path": "/emails"' in pi("get", "SC-401")
    assert not Path("generated").exists()
    for sid in ("SC-401", "SC-403"):
        assert sid + " passed" in pi("run", sid)
    red = pi("run", "SC-402", code=1)
    assert "AssertionError" in red
    observed = read(Path("verification/traces/SC-402.json"))
    assert observed["behavior"] == "failed" and observed["http"]["status"] == "passed"
    assert [row["index"] for row in observed["http"]["exchanges"]] == [1, 2]
    reviewed = freeze_fixture("SC-401", "SC-403")
    sha = reviewed["sha256"]
    api = reviewed["api"]
    assert reviewed["evidence"]["SC-402"]["kind"] == "red"
    assert len(api["expected"]) == 13
    assert set(api["inputs"]["sources"]) == {"main.tsp", "email.tsp"}
    assert api["compatibility"]["status"] == "first-release"
    state("architecture", "0" * 64)
    assert "Нет независимого одобрения" in pi("ready", code=2)
    state("architecture", sha)
    assert "implementation" in pi("codegen", code=2)
    before = imported.read_bytes()
    imported.write_bytes(before + b"\n// stale imported bytes\n")
    assert "freeze" in pi("ready", code=2)
    imported.write_bytes(before)
    assert "критерии одобрены" in pi("ready")
    state("implementation", sha)
    assert not RECEIPT.exists()
    assert '"status": "generated"' in pi("codegen")
    assert RECEIPT.is_file()
    assert read(LOCK)["api"]["expected"] == api["expected"]
    assert '"status": "passed"' in pi("codegen-check")
    assert "нет полного успешного verify" in pi("drift", code=1)
    service.write_text(normal)
    state("verification", sha)
    assert '"passed": 3' in pi("verify")
    assert '"drift": 0' in pi("drift")
    assert all(r["status"] == "passed" for r in read(PASS)["runs"].values())
    assert '"sdk": true' in PASS.read_text()
    for path in (
        "reports/consistency-report.json",
        "verification/scenario-manifest.json",
        "verification/traceability.json",
        "reports/scenario-report.html",
    ):
        assert "Synthetic enquiry" not in Path(path).read_text()
    accepted, previous = PASS.read_bytes(), BASE.read_bytes()
    original = RECEIPT.read_bytes()
    RECEIPT.write_bytes(original + b"\n# wrong generated output\n")
    changed = RECEIPT.read_bytes()
    assert "receipt.py" in pi("verify", code=1)
    assert "receipt.py" in pi("codegen-check", code=1)
    assert (
        RECEIPT.read_bytes() == changed
        and PASS.read_bytes() == accepted
        and BASE.read_bytes() == previous
    )
    state("implementation", sha)
    assert "ручные правки" in pi("codegen", code=2)
    assert RECEIPT.read_bytes() == changed
    RECEIPT.write_bytes(original)


def test_update_against_external_baseline_replays_older_sdk(
    project, tmp_path, monkeypatch
):
    if not shutil.which("oasdiff"):
        pytest.skip("optional pinned oasdiff not installed")
    baseline = tmp_path / "published-openapi.json"
    shutil.copyfile(EXAMPLE / "generated/openapi.json", baseline)
    base_hash = hashlib.sha256(baseline.read_bytes()).hexdigest()
    monkeypatch.delenv("PI_TYPESPEC_RELEASE")
    monkeypatch.setenv("PI_TYPESPEC_BASELINE", str(baseline))
    monkeypatch.setenv("PI_TYPESPEC_BASELINE_SHA256", base_hash)
    Path("spec/contracts/profile.yaml").write_text(
        "package: email_pilot_client\nrelease: update\nbaseline_id: fixture-v1\n"
    )
    examples = Path("tests/scenarios/http-cases.yaml")
    samples = yaml.safe_load(examples.read_text())
    samples["SC-401"]["baseline"] = True
    samples["SC-402"]["baseline"] = True
    examples.write_text(yaml.safe_dump(samples, sort_keys=False))
    source = Path("spec/contracts/main.tsp")
    rewrite(source, "model Email {", "model Email {\n  sourceLabel?: string;")
    rewrite(source, "model Receipt {", "model Receipt {\n  traceLabel?: string;")
    state("architecture")
    for sid in APP_IDS:
        pi("run", sid)
    reviewed = freeze_fixture(*APP_IDS)
    sha = reviewed["sha256"]
    assert reviewed["api"]["compatibility"] == {
        "status": "compatible",
        "id": "fixture-v1",
        "sha256": base_hash,
        "scenarios": ["SC-401", "SC-402"],
    }
    state("architecture", sha)
    pi("ready")
    state("implementation", sha)
    assert '"status": "generated"' in pi("codegen")
    assert "trace_label" in RECEIPT.read_text()
    state("verification", sha)
    pi("verify")
    assert set(read(PASS)["contracts"]["baseline_runs"]) == {"SC-401", "SC-402"}
    assert (
        read(PASS)["contracts"]["baseline_runs"]["SC-402"]["http"]["status"] == "passed"
    )
    baseline.write_bytes(baseline.read_bytes() + b"\n")
    assert "SHA-256" in pi("verify", code=2)
    monkeypatch.setenv(
        "PI_TYPESPEC_BASELINE_SHA256", hashlib.sha256(baseline.read_bytes()).hexdigest()
    )
    assert "freeze" in pi("verify", code=2)
    rewrite(source, "@minLength(1) taskId?: string;", "taskId?: int32;")
    assert "Несовместимый OpenAPI" in pi("validate", code=2)


def test_profile_configuration_import_and_operation_mismatch_fail_closed(
    project, monkeypatch
):
    monkeypatch.delenv("PI_TYPESPEC_RELEASE")
    assert "Первый выпуск" in cli("validate", code=2)
    monkeypatch.setenv("PI_TYPESPEC_RELEASE", "first-release")
    path = Path("spec/contracts/main.tsp")
    original = path.read_text()
    path.write_text('import "../arbitrary.js";\n' + original)
    assert "импорт TypeSpec" in cli("validate", code=2)
    path.write_text(original.replace('@operationId("receiveEmail")', ""))
    assert "явный уникальный @operationId" in cli("validate", code=2)
    path.write_text(
        original.replace('@operationId("receiveEmail")', '@operationId("renamed")')
    )
    assert "receiveEmail" in cli("validate", code=2)
    path.write_text(original)
    (feature,) = Path("spec/features/api").glob("*.feature")
    rewrite(feature, "@SC-401 @OP-receiveEmail", "@SC-401")
    assert "прямой @OP" in cli("validate", code=2)


def test_project_lock_fails_closed(project):
    state("architecture")
    lock_dir = Path(str(STATE) + ".lock")
    lock_dir.mkdir()
    (lock_dir / "owner").write_text("synthetic-controller")
    assert "контроллер занят" in cli("validate", code=2).lower()
    assert "другому запуску" in pi("validate", "--lock-held", "unrelated", code=2)
    assert '"status": "preview"' in pi(
        "validate", "--lock-held", "synthetic-controller"
    )
    assert lock_dir.is_dir()


def test_corrupt_http_metadata_after_green_bdd_is_not_a_pass(tmp_path, monkeypatch):
    pytest.importorskip("openapi_core")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import scenario_runner

    case = dict(
        id="SC-401",
        uc="UC-401",
        name="Example",
        file="spec/features/api/email.feature",
        steps=[{"text": "observed"}],
        invariants={},
        operation="receiveEmail",
    )
    context = dict(
        document={},
        operations={"receiveEmail": {"path": "/emails", "method": "post"}},
        cases={"SC-401": {"exchanges": []}},
    )

    def complete_bdd(cmd, *, env, **_):
        Path(env["SCENARIO_RESULT"]).write_text(
            json.dumps(
                {
                    "results": [
                        {
                            "name": case["name"],
                            "file": case["file"],
                            "test": "test_validation",
                            "steps": [{"name": "observed", "status": "passed"}],
                        }
                    ],
                    "spans": [],
                }
            )
        )
        wire = read(Path(env["SCENARIO_HTTP_CONTEXT"]))
        Path(wire["evidence"]).write_text("private wire fixture: not JSON")
        return subprocess.CompletedProcess(cmd, 0, stdout="private fixture", stderr="")

    monkeypatch.setattr(scenario_runner.subprocess, "run", complete_bdd)
    monkeypatch.chdir(tmp_path)
    run = scenario_runner.run_case(
        {"runner": "python", "environment": "fixture"},
        case,
        {},
        http=context,
        persist=False,
    )
    assert run["behavior"] == "passed"
    assert run["status"] == "error" and run["http"]["status"] == "failed"
    assert "private" not in json.dumps(run)
    assert not PASS.exists()


def test_failed_sdk_rename_restores_previous_clean_tree(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from scenario_contract import GENERATED, PENDING, manifest, materialize

    monkeypatch.chdir(tmp_path)
    GENERATED.mkdir()
    (GENERATED / "openapi.json").write_text("previous")
    fresh = tmp_path / "scratch"
    fresh.mkdir()
    (fresh / "openapi.json").write_text("new")
    prior = manifest(GENERATED)
    original_rename = Path.rename

    def fail_install(self, target):
        if self.name == "new":
            raise OSError("synthetic filesystem error during installation")
        return original_rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_install)
    with pytest.raises(OSError, match="synthetic filesystem error"):
        materialize(
            {"output": fresh, "old_sdk": None},
            {"previous": prior, "expected": manifest(fresh)},
            lambda: None,
        )
    assert manifest(GENERATED) == prior and not PENDING.exists()


def test_symlinked_qa_directory_cannot_escape_input_snapshot(project, tmp_path):
    helper = tmp_path / "synthetic-qa"
    helper.mkdir()
    (helper / "sample.py").write_text("EXPECTED = 1\n")
    Path("tests/synthetic-qa").symlink_to(helper, target_is_directory=True)
    assert "Ссылка запрещена" in cli("validate", code=2)


def test_http_adapter_blocks_unapproved_host_before_transport(monkeypatch):
    httpx2 = pytest.importorskip("httpx2")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from scenario_http import WireError, attach_raw

    def unexpected(_request):
        pytest.fail("Request reached the transport")

    with httpx2.Client(
        transport=httpx2.MockTransport(unexpected), trust_env=False
    ) as transport:
        attach_raw(transport)
        with pytest.raises(WireError, match="loopback"):
            transport.get("https://non-test.example.invalid/emails")
