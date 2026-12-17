"""Loaded only in the isolated pytest process for one scenario."""

import json
import os
import sys
from pathlib import Path

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

sid = os.environ["SCENARIO_ID"]
provider = TracerProvider()
exporter = InMemorySpanExporter()
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)
tracer = provider.get_tracer("pi.scenarios")
root = Path.cwd()
results = []
calls = set()
edges = set()
contexts = []
prefix = str(root) + os.sep


def record_call(frame, event, arg):
    if event != "call":
        return
    code = frame.f_code
    if not code.co_filename.startswith(prefix):
        return
    path = code.co_filename[len(prefix) :]
    if path.startswith((".venv/", "venv/", "tests/")):
        return
    calls.add((path, code.co_qualname, code.co_firstlineno))
    parent = frame.f_back
    if parent and parent.f_code.co_filename.startswith(prefix):
        edges.add((parent.f_code.co_filename[len(prefix) :], path))


@pytest.hookimpl(tryfirst=True)
def pytest_bdd_apply_tag(tag, function):
    if tag == sid:
        function.pi_selected = True
    if (
        tag.startswith(("SC-", "UC-", "REQ-", "BUG-", "INV-", "OP-"))
        or tag == "regression"
    ):
        return True
    return None


def pytest_collection_modifyitems(items):
    items[:] = [item for item in items if getattr(item.obj, "pi_selected", False)]


def begin(name, kind, **attributes):
    ctx = tracer.start_as_current_span(
        name,
        attributes={
            "spec.scenario_id": sid,
            "spec.use_case_id": os.environ["SCENARIO_UC"],
            "pi.kind": kind,
            **attributes,
        },
    )
    ctx.__enter__()
    contexts.append(ctx)


def finish():
    contexts.pop().__exit__(None, None, None)


def pytest_bdd_before_scenario(request, feature, scenario):
    results.append(
        dict(
            test=request.node.nodeid,
            file=str(Path(feature.filename).resolve().relative_to(root)),
            name=scenario.name,
            steps=[],
        )
    )
    begin(sid, "scenario")
    global previous
    previous = sys.getprofile()
    sys.setprofile(record_call)


def pytest_bdd_before_step(step, step_func):
    begin(
        step.name,
        "step",
        **{"code.function.name": step_func.__qualname__, "component": "pytest-bdd"},
    )


def pytest_bdd_after_step(step):
    results[-1]["steps"].append(dict(name=step.name, status="passed"))
    finish()


def pytest_bdd_step_error(step, exception):
    results[-1]["steps"].append(
        dict(name=step.name, status="failed", error=type(exception).__name__)
    )
    trace.get_current_span().set_status(trace.StatusCode.ERROR)
    if len(contexts) > 1:
        finish()


def pytest_bdd_after_scenario():
    sys.setprofile(previous)
    while contexts:
        finish()


def pytest_runtest_logreport(report):
    if results and report.nodeid == results[-1]["test"]:
        if report.skipped or report.failed or hasattr(report, "wasxfail"):
            results[-1]["invalid"] = True


def pytest_sessionfinish():
    spans = []
    finished = exporter.get_finished_spans()
    active = {
        s.context.trace_id
        for s in finished
        if s.attributes.get("pi.kind") == "scenario"
    }
    for span in sorted(finished, key=lambda x: x.start_time):
        if span.context.trace_id not in active:
            continue
        attrs = span.attributes
        spans.append(
            dict(
                name=span.name,
                kind=attrs.get("pi.kind", "operation"),
                trace_id=f"{span.context.trace_id:032x}",
                span_id=f"{span.context.span_id:016x}",
                parent=f"{span.parent.span_id:016x}" if span.parent else None,
                start_ns=span.start_time,
                duration_ns=span.end_time - span.start_time,
                status=span.status.status_code.name,
                **{
                    k: attrs[k]
                    for k in (
                        "component",
                        "code.function.name",
                        "state.from",
                        "state.to",
                    )
                    if k in attrs
                },
            )
        )
    Path(os.environ["SCENARIO_RESULT"]).write_text(
        json.dumps(
            dict(results=results, spans=spans, calls=sorted(calls), edges=sorted(edges))
        ),
        encoding="utf-8",
    )
