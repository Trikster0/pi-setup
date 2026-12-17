"""Model topology must never substitute for a captured operation or its parent."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

import pytest

pytest.importorskip("gherkin")
ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = ROOT / "config/skills/dev-pipeline/scripts"
sys.path.insert(0, str(SCRIPTS))
from scenario_atlas import evidence, excerpt, validate  # noqa: E402
from scenario_spec import digest, mapping  # noqa: E402


def test_excerpt_uses_python_line_numbers(tmp_path):
    source = tmp_path / "module.py"
    # Form feeds separate sections, not physical Python lines.
    raw = b"# section\f\nother = 1\n@track\ndef submit():\n    return 2\n"
    source.write_bytes(raw)
    assert excerpt(source, "submit", 3, digest(raw)) == [
        "@track",
        "def submit():",
        "    return 2",
    ]


def test_repeated_visits_and_edges():
    model = mapping(ROOT / "examples/order-flow.yaml")
    validate(model)
    model["entities"]["o1042"]["path"] = [
        "held:first",
        "retry",
        "held:retry",
        "handoff",
    ]
    with pytest.raises(ValueError, match="Нет ребра"):
        validate(model)
    for frame in model["positions"].values():
        frame["edges"].append(["retry", "held", "M0 0H50"])
    validate(model)
    model["positions"]["small"]["edges"].pop()
    with pytest.raises(ValueError, match="Разные связи"):
        validate(model)


def test_same_event_different_step_parents():
    # SC-308 fixture only: A and B reserve the same quantity in the same trace.
    def span(kind, name, key, parent=None, **extra):
        return dict(
            kind=kind, name=name, span_id=key, parent=parent, trace_id="one", **extra
        )

    event = {"state.from": "5", "state.to": "0"}
    spans = [span("scenario", "SC-308", "root")]
    steps = []
    for order in ["A", "B"]:
        text = f"принять reserve {order} 5"
        steps.append(dict(type="Action", text=text))
        spans.append(span("step", text, order, "root"))
        spans.append(span("operation", "Резерв", "op" + order, order, **event))
    run = dict(
        version={},
        id="SC-308",
        status="passed",
        trace_id="one",
        spans=spans,
        calls=[["src/api.py", "dispatch", 6]],
    )
    case = dict(
        id="SC-308",
        name="Отмена и возврат",
        requirements={"REQ-307": "Другая заявка"},
        steps=steps,
        status="passed",
        run=run,
    )
    projects = {
        "project": (
            Path.cwd(),
            dict(version={}, scenarios={"SC-308": case}),
            {"src/api.py": ""},
        )
    }

    def resolve(n):
        link = dict(case="SC-308", rule="REQ-307", step=n, when=steps[n - 1]["text"])
        return evidence(link, projects, set())

    for n, order in enumerate(["A", "B"], 1):
        item = resolve(n)
        assert item["parent"] == order
        assert item["operations"] == [
            dict(id="op" + order, name="Резерв", before="5", after="0", code=None)
        ]
    # A mismatched run cannot be evidence of reuse, even with a matching version.
    projects["project"][1]["scenarios"]["SC-309"] = dict(case, id="SC-309")
    spans[-1]["code.function.name"] = "dispatch"
    assert resolve(2)["operations"][0]["code"]["cases"] == ["SC-308"]
    spans[-1]["parent"] = "missing"
    assert resolve(2)["operations"] == []
    spans[-1]["trace_id"] = "another"
    assert resolve(1)["operations"] == []


def test_cli_export_and_stale_inputs(tmp_path, monkeypatch):
    example = ROOT / "examples"
    model = tmp_path / "order.yaml"
    model.write_text(
        (example / "order-flow.yaml").read_text().replace("Атлас заказа", "</script>")
    )
    monkeypatch.setenv("OTEL_TRACES_SAMPLER", "always_on")

    def cli(*args, expected=0):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "scenario.py"), *args],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == expected, proc.stdout + proc.stderr
        return proc.stderr

    for project, sid in [("shipping", "SC-102"), ("inventory", "SC-202")]:
        folder = tmp_path / project
        shutil.copytree(
            example / project,
            folder,
            ignore=shutil.ignore_patterns(
                "verification", "reports", "__pycache__", ".pytest_cache"
            ),
        )
        monkeypatch.chdir(folder)
        monkeypatch.setenv(
            "PI_SCENARIO_APPROVAL",
            (example / f"approvals/{project}.sha256").read_text().strip(),
        )
        cli("run", sid)

    report = Path("reports/scenario-report.html")
    atlas = Path("reports/scenario-atlas.html")
    assert not atlas.exists() and "scenario-atlas.html" not in report.read_text()
    args = ["drift", "--atlas", str(model), "--atlas-project", "shipping=../shipping"]
    # Partial runs: the exporter must not turn a non-zero drift into a pass.
    cli(*args, expected=1)
    assert 'href="scenario-atlas.html"' in report.read_text()
    content = atlas.read_text()
    assert content.count("</script>") == 1
    assert "def reserve(" not in content and "def shipping_fee(" not in content

    def links():
        raw = atlas.read_text().split("warnings}=", 1)[1]
        return json.JSONDecoder().raw_decode(raw)[0]["links"]

    data = links()
    assert data["first"]["parent"] != data["retry"]["parent"]
    assert [op["name"] for op in data["first"]["operations"]] == [
        "Проверка заявки",
        "Резерв",
    ]
    assert [op["name"] for op in data["retry"]["operations"]] == ["Проверка заявки"]
    assert data["free"]["operations"][0]["code"]["symbol"] == "shipping_fee"
    assert data["reserve"]["status"] == "missing" and not data["reserve"]["operations"]
    source = Path("src/inventory.py")
    # Another export in the same project must not enable source on this server.
    with subprocess.Popen(
        [sys.executable, str(SCRIPTS / "scenario.py"), "serve", *args[1:]],
        stdout=subprocess.PIPE,
        text=True,
    ) as server:
        try:
            address = server.stdout.readline().strip()
            assert address.startswith("http://127.0.0.1:")
            cli(*args, "--atlas-source", str(source), expected=1)
            assert "def reserve(" in atlas.read_text()
            assert "def shipping_fee(" not in atlas.read_text()
            with urlopen(address + "scenario-atlas.html", timeout=5) as response:
                assert "def reserve(" not in response.read().decode()
        finally:
            server.terminate()
    source.write_text(source.read_text() + "\n")
    cli(*args, expected=1)
    assert links()["retry"]["status"] == "stale" and not links()["retry"]["operations"]
    Path("../shipping/src/shipping.py").write_text("# changed")
    assert "устарел" in cli(*args, expected=2)
