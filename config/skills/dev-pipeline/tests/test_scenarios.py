"""Executable regression checks for the scenario gate."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("gherkin")
ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = ROOT / "config/skills/dev-pipeline/scripts"
sys.path.insert(0, str(SCRIPTS))
from scenario_graph import impact, publish  # noqa: E402
from scenario_spec import compile_spec, snapshot, violations  # noqa: E402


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
    monkeypatch.setenv(
        "PI_SCENARIO_APPROVAL",
        (ROOT / "examples/approvals/python.sha256").read_text().strip(),
    )
    monkeypatch.chdir(folder)
    return folder


def cli(*args, code=0):
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "scenario.py"), *args],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == code, proc.stdout + proc.stderr
    return proc.stdout + proc.stderr


def modify(name, old, new):
    p = Path(name)
    text = p.read_text()
    assert old in text
    p.write_text(text.replace(old, new))


def test_end_to_end_and_stale(project):
    cli("verify")
    manifest = json.loads(Path("verification/scenario-manifest.json").read_text())
    run = manifest["scenarios"]["SC-001"]["run"]
    assert run["calls"][0][:2] == ["src/account.py", "deposit"]
    assert "Пополнение" in Path("reports/execution/SC-001.mmd").read_text()
    assert any(Path("reports/allure-results").glob("*-result.json"))
    assert any(s.get("parent") for s in run["spans"])
    cli("drift")
    modify("src/account.py", "balance + amount", "balance - amount")
    assert "stale" in cli("drift", code=1)
    assert "AssertionError" in cli("verify", code=1)
    modify("tests/scenarios/test_balance.py", "== 15", "== 5")
    assert "freeze" in cli("verify", code=2)


@pytest.mark.parametrize(
    "old,new",
    [
        ("@SC-001", "@SC-001 @SC-002"),
        ("@UC-001", "@UC-002"),
        ("@REQ-001", "@REQ-002"),
        ("@INV-001", "@INV-005"),
        ("Then ", "And "),
        ("Given ", "When "),
    ],
)
def test_invalid_contract(project, old, new):
    modify("spec/features/balance.feature", old, new)
    with pytest.raises(ValueError):
        compile_spec()


def test_missing_skipped_and_undefined(project):
    path = "tests/scenarios/test_balance.py"
    modify(path, "assert updated == 15", "import pytest\n    pytest.skip()")
    cli("run", "SC-001", code=1)
    modify(path, "на счёте пятнадцать рублей", "другой шаг")
    cli("run", "SC-001", code=1)
    Path(path).write_text("def test_unrelated():\n    pass\n")
    cli("run", "SC-001", code=1)


def test_invariant_failure_and_trace(project):
    modify("spec/invariants.yaml", ": 1", ": 2")
    assert "INV-001" in cli("run", "SC-001", code=1)
    assert violations(
        dict(
            before=[["a", "b"]],
            forbidden=["b"],
            required=["c"],
            transitions=[["a", "b"]],
        ),
        [{"name": "b", "kind": "operation"}, {"name": "a", "kind": "operation"}],
    ) == ["нет события c", "запрещено b", "нарушен порядок a → b", "нет перехода a → b"]


def test_impact_reverse_imports_and_fallback(project):
    Path("src/helper.py").write_text("value=1")
    Path("src/account.py").write_text("from src.helper import value")
    config, cases = compile_spec()
    version, files = snapshot(config)
    Path("verification").mkdir()
    Path("verification/baseline.json").write_text(
        json.dumps(
            dict(
                files=files,
                incomplete=[],
                edges=[],
                paths={"SC-001": ["src/account.py"], "SC-002": ["other.py"]},
            )
        )
    )
    cases["SC-002"] = {}
    assert impact(cases, {**files, "src/helper.py": "changed"})["scenarios"] == [
        "SC-001"
    ]
    assert len(impact(cases, {**files, "settings.yaml": "changed"})["scenarios"]) == 2


def test_html_and_generation(project):
    modify(
        "spec/features/balance.feature",
        "Scenario: Пополнение",
        "Scenario: </script> Пополнение",
    )
    config, cases = compile_spec()
    version, files = snapshot(config)
    publish(cases, version, files, False)
    assert Path("reports/scenario-report.html").read_text().count("</script>") == 1
    assert "@BUG-012 @regression" in cli("regression", "SC-001", "--bug", "BUG-012")


def test_effective_delta(project):
    p = Path("spec/balance.md")
    change = Path("spec/changes/new")
    change.mkdir(parents=True)
    (change / p.name).write_text(p.read_text().replace("## UC", "## ADDED UC"))
    p.unlink()
    assert "SC-001" in compile_spec("new")[1]
    cli("validate", "--change", "new")


def test_regression_from_review(project):
    reviews = Path(".pi/reviews")
    reviews.mkdir(parents=True)
    finding = dict(
        bug="BUG-012",
        issue="Повтор платежа",
        regression=dict(
            source="SC-001",
            given="платёж зачислен",
            when="приходит дубликат",
            then="баланс не меняется",
        ),
    )
    (reviews / "qa.json").write_text(json.dumps(dict(findings=[finding])))
    draft = cli("regression", "SC-002", "--bug", "BUG-012")
    assert "@SC-002 @INV-001 @BUG-012 @regression" in draft
    assert "Then баланс не меняется" in draft
    assert "SC-002" not in compile_spec()[1]


def test_python_uses_current_source_even_with_same_timestamp(project):
    import os
    import py_compile

    p = Path("src/account.py")
    stat = p.stat()
    py_compile.compile(
        str(p), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP
    )
    modify(p, "balance + amount", "balance - amount")
    os.utime(p, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert "AssertionError" in cli("run", "SC-001", code=1)


def test_invariant_requires_business_events():
    step = {"kind": "step", "name": "Пополнение"}
    event = {"kind": "operation", "name": "Пополнение"}
    rule = {"count": {"Пополнение": 1}}
    assert violations(rule, [step])
    assert violations({"forbidden": ["Ошибка"]}, [step])
    assert not violations(rule, [step, event])
    assert violations(rule, [step, event, event])


def test_delta_and_environment_identity(project, monkeypatch):
    from spec_check import base_hash, parse_base

    p = Path("spec/balance.md")
    baseline = base_hash(parse_base(p.read_text())["UC-001"])
    delta = Path("spec/changes/other/balance.md")
    delta.parent.mkdir(parents=True)
    delta.write_text(
        p.read_text()
        .replace("## UC", "## MODIFIED UC")
        .replace("средства не списаны", "операция отменена")
        + f"- **База**: {baseline}\n"
    )
    with Path("spec/scenarios.yaml").open("a") as out:
        out.write("environment_keys: [DEMO_MODE]\n")
    cli("run", "SC-001")
    assert "stale" in cli("drift", "--change", "other", code=1)
    monkeypatch.setenv("DEMO_MODE", "for-test-only")
    assert "stale" in cli("drift", code=1)
    assert (
        "for-test-only" not in Path("verification/scenario-manifest.json").read_text()
    )


def test_freeze_is_not_approval(project, monkeypatch):
    modify("src/account.py", "balance + amount", "balance - amount")
    modify("tests/scenarios/test_balance.py", "== 15", "== 5")
    cli("run", "SC-001")
    cli("freeze", code=2)
    cli("freeze", "--existing", "SC-001=контрольный расчёт")
    assert "одобр" in cli("verify", code=2)
    approval = json.loads(cli("review"))["sha256"]
    monkeypatch.setenv("PI_SCENARIO_APPROVAL", approval)
    cli("ready")
    modify("tests/scenarios/test_balance.py", "== 5", "!= 15")
    cli("run", "SC-001")
    cli("freeze", "--existing", "SC-001=изменена проверка")
    cli("ready", code=2)
    cli("verify", code=2)


def test_red_needs_assertion_and_is_bound_to_contract(project, monkeypatch):
    modify("src/account.py", "balance + amount", "balance - amount")
    modify(
        "tests/scenarios/test_balance.py", "assert updated == 15", "raise RuntimeError"
    )
    cli("run", "SC-001", code=1)
    cli("freeze", code=2)
    modify(
        "tests/scenarios/test_balance.py", "raise RuntimeError", "assert updated == 15"
    )
    cli("run", "SC-001", code=1)
    cli("freeze")
    review = json.loads(cli("review"))
    assert review["evidence"]["SC-001"]["kind"] == "red"
    monkeypatch.setenv("PI_SCENARIO_APPROVAL", review["sha256"])
    cli("ready")
    Path(".pi").mkdir(exist_ok=True)
    Path(".pi/pipeline-state.json").write_text(
        json.dumps({"task": "shipping", "scenarioApproval": review["sha256"]})
    )
    ready = ("ready", "--change", "shipping", "--pi")
    cli(*ready)
    modify("src/account.py", "balance - amount", "balance + amount")
    assert "implementation" in cli(*ready, code=2)
    cli("verify", "--change", "shipping", "--pi")
    assert len(list(Path("reports/allure-results").glob("*-result.json"))) == 1


@pytest.mark.parametrize("language", ["python", "rust"])
def test_symbol_impact_and_unified_graph(tmp_path, monkeypatch, language):
    from scenario_graph import graph
    from scenario_spec import OUT, save

    folder = tmp_path / "app"
    shutil.copytree(
        ROOT / "examples" / language,
        folder,
        ignore=shutil.ignore_patterns(
            "reports", "verification", "target", "__pycache__"
        ),
    )
    monkeypatch.chdir(folder)
    config, cases = compile_spec()
    if language == "python":
        name = "src/account.py"
        extra = "\ndef refund(balance, amount):\n    return balance - amount\n"
    else:
        name = "src/lib.rs"
        extra = "\npub fn refund(balance:u32, amount:u32)->u32 { balance - amount }\n"
    with Path(name).open("a") as out:
        out.write(extra)
    version, files = snapshot(config)
    cases["SC-002"] = dict(cases["SC-001"], id="SC-002")
    for sid, symbol in [("SC-001", "deposit"), ("SC-002", "refund")]:
        save(
            OUT / "traces" / f"{sid}.json",
            dict(
                id=sid,
                status="passed",
                version=version,
                calls=[[name, symbol, 5]],
                spans=[],
                test="test_" + sid,
                trace_id="trace_" + sid,
            ),
        )
    publish(cases, version, files, True, full=True)
    links = json.loads((OUT / "traceability.json").read_text())["links"]
    assert [f"{name}:5 deposit", name] in links
    if language == "rust":
        assert ["tests/scenarios/main.rs", "src/lib.rs"] in links
    assert graph(files)[1] == []
    modify(name, "balance + amount", "balance + 2 * amount")
    report = impact(cases, snapshot(config)[1])
    assert report["scenarios"] == ["SC-001"]
    assert report["symbols"] == {name: ["deposit"]}


def test_removal_requires_approval_and_retires_id(project, monkeypatch):
    feature = Path("spec/features/balance.feature")
    original = feature.read_text()
    feature.write_text(
        original
        + original[original.index("  @REQ-") :]
        .replace("SC-001", "SC-002")
        .replace("Scenario: Пополнение", "Scenario: Второе пополнение")
    )
    modify("spec/balance.md", "SC-001", "SC-001, SC-002")
    for sid in ("SC-001", "SC-002"):
        cli("run", sid)
    cli(
        "freeze",
        "--existing",
        "SC-001=исходный пример",
        "--existing",
        "SC-002=второй пример",
    )
    monkeypatch.setenv("PI_SCENARIO_APPROVAL", json.loads(cli("review"))["sha256"])
    cli("verify")
    feature.write_text(original)
    modify("spec/balance.md", "SC-001, SC-002", "SC-001")
    cli("run", "SC-001")
    cli("freeze", "--existing", "SC-001=исходный пример")
    assert "одобр" in cli("verify", code=2)
    review = json.loads(cli("review"))
    assert review["retired"] == ["SC-002"]
    monkeypatch.setenv("PI_SCENARIO_APPROVAL", review["sha256"])
    cli("verify")
    assert not Path("verification/traces/SC-002.json").exists()
    assert not Path("reports/execution/SC-002.mmd").exists()
    assert not Path("reports/allure-results/SC-002-result.json").exists()
    assert list(Path(".pi/scenario-archive").rglob("SC-002.json"))
