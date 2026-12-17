"""Run one case in a fresh process. Exit zero alone never counts as a pass."""

import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from scenario_spec import OUT, REPORT, SCRIPTS, read_json, save, violations


def rust_result(features, case, telemetry):
    rows = [(feature, e) for feature in features for e in feature["elements"]]
    if len(rows) != 1:
        return {}
    feature, row = rows[0]
    if case["id"] not in [t["name"].lstrip("@") for t in row["tags"]]:
        return {}
    if any(
        hook["result"]["status"] != "passed"
        for key in ("before", "after")
        for hook in row.get(key, [])
    ):
        return {}
    steps = []
    for step in row["steps"]:
        result = step["result"]
        entry = dict(name=step["name"], status=result["status"])
        if result["status"] == "failed" and "assertion " in (
            result.get("error_message") or ""
        ):
            entry["error"] = "AssertionError"
        steps.append(entry)
    spans = sorted(telemetry, key=lambda s: s["start_ns"])
    calls = []
    if spans:
        roots = [
            s for s in spans if s["kind"] == "scenario" and s["name"] == case["id"]
        ]
        if len(roots) != 1 or any(s["trace_id"] != roots[0]["trace_id"] for s in spans):
            raise ValueError("Трасса Rust не соответствует сценарию")
        calls = [
            [s["code.file.path"], s["code.function.name"], int(s["code.line.number"])]
            for s in spans
            if s["kind"] == "operation"
            and all(
                k in s
                for k in ("code.file.path", "code.function.name", "code.line.number")
            )
        ]
    else:
        spans = [
            dict(
                name=s["name"],
                duration_ns=s["result"]["duration"],
                status=s["result"]["status"],
                component="Cucumber Rust",
                kind="step",
            )
            for s in row["steps"]
        ]
    return dict(
        results=[
            dict(
                test="scenarios::" + case["id"],
                file=str(Path(feature["uri"]).resolve().relative_to(Path.cwd())),
                name=row["name"],
                steps=steps,
            )
        ],
        spans=spans,
        calls=calls,
    )


def run_case(config, case, version, *, http=None, client_root=None, persist=True):
    sid = case["id"]
    start = time.time_ns()
    run_id = uuid.uuid4().hex
    result = dict(
        id=sid,
        version=version,
        runner=config["runner"],
        environment=config["environment"],
        run_id=run_id,
        steps=[],
        spans=[],
        calls=[],
        edges=[],
        errors=[],
        status="error",
        exit=None,
    )
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "result.json"
        env = dict(
            os.environ,
            SCENARIO_ID=sid,
            SCENARIO_UC=case["uc"],
            SCENARIO_RESULT=str(target),
            SCENARIO_SPANS=str(Path(tmp) / "spans.json"),
        )
        wire = None
        if http and case.get("operation"):
            op = case["operation"]
            wire = dict(
                document=http["document"],
                id=sid,
                operation={"id": op, **http["operations"][op]},
                case=http["cases"][sid],
                evidence=str(Path(tmp) / "http.json"),
                client_root=str(client_root.resolve())
                if client_root is not None
                else None,
            )
            wire_path = Path(tmp) / "http-context.json"
            save(wire_path, wire)
            env.update(
                SCENARIO_HTTP_CONTEXT=str(wire_path),
                SCENARIO_HTTP_CLIENT="sdk" if client_root is not None else "raw",
            )
        else:
            env.pop("SCENARIO_HTTP_CONTEXT", None)
            env.pop("SCENARIO_HTTP_CLIENT", None)
        if config["runner"] == "python":
            env["PYTHONPYCACHEPREFIX"] = str(Path(tmp) / "bytecode")
            env["PYTHONPATH"] = os.pathsep.join(
                filter(
                    None,
                    [
                        str(SCRIPTS),
                        str(client_root.resolve()) if client_root is not None else None,
                        env.get("PYTHONPATH"),
                    ],
                )
            )
            cmd = [
                sys.executable,
                "-m",
                "pytest",
                "-p",
                "scenario_pytest",
                "-q",
                "tests/scenarios",
            ]
        else:
            cmd = [
                "cargo",
                "test",
                "--locked",
                "--test",
                "scenarios",
                "--",
                "--tags",
                "@" + sid,
            ]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, env=env, timeout=600
            )
            result["exit"] = proc.returncode
            raw = read_json(target)
            if raw is not None and config["runner"] == "rust":
                raw = rust_result(raw, case, read_json(Path(env["SCENARIO_SPANS"]), []))
            if not raw or len(raw.get("results", [])) != 1:
                result["status"] = "missing" if proc.returncode in (0, 5) else "error"
                result["errors"].append("Ожидался один результат BDD")
            else:
                test = raw["results"][0]
                result.update(
                    test=test["test"],
                    steps=test["steps"],
                    spans=raw["spans"],
                    calls=raw.get("calls", []),
                    edges=raw.get("edges", []),
                )
                expected = [s["text"] for s in case["steps"]]
                if (case["name"], case["file"]) != (test["name"], test["file"]):
                    result["errors"].append("Тест ссылается на другой сценарий")
                elif any(s["status"] != "passed" for s in test["steps"]):
                    result["status"] = "failed"
                    result["errors"].extend(
                        f"{s['name']}: {s.get('error', s['status'])}"
                        for s in test["steps"]
                        if s["status"] != "passed"
                    )
                elif [s["name"] for s in test["steps"]] != expected:
                    result["status"] = "missing"
                    result["errors"].append("Пропущенные или неверные шаги")
                elif test.get("invalid"):
                    result["errors"].append("Пропуск, xfail или ошибка выполнения")
                elif proc.returncode != 0:
                    result["errors"].append(f"Код возврата {proc.returncode}")
                else:
                    for key, rule in case["invariants"].items():
                        result["errors"].extend(
                            f"{key}: {e}" for e in violations(rule, result["spans"])
                        )
                    result["status"] = "failed" if result["errors"] else "passed"
            if wire:
                from scenario_http import assess

                result["behavior"] = result["status"]
                evidence = read_json(Path(wire["evidence"]), [])
                issues = assess(wire, evidence, require_sdk=client_root is not None)
                result["http"] = dict(
                    status="failed" if issues else "passed",
                    exchanges=evidence if not issues else [],
                    errors=issues,
                )
                if issues:
                    result["status"] = "failed"
                    result["errors"].extend("HTTP: " + issue for issue in issues)
            elif result["status"] != "passed":
                print((proc.stdout + proc.stderr)[-3000:], file=sys.stderr)
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            subprocess.TimeoutExpired,
        ) as exc:
            if wire:
                message = f"Сбой инструмента API-сценария: {type(exc).__name__}"
                result.setdefault("behavior", result["status"])
                result["http"] = dict(status="failed", exchanges=[], errors=[message])
                result["errors"].append(message)
            else:
                result["errors"].append(str(exc))
            result["status"] = "error"
    end = time.time_ns()
    result["duration_ms"] = round((end - start) / 1e6, 2)
    result["trace_id"] = next(
        (s["trace_id"] for s in result["spans"] if "trace_id" in s), run_id
    )
    for s in result["spans"]:
        s.update({"spec.scenario_id": sid, "spec.use_case_id": case["uc"]})
    result["started_ms"] = start // 1000000
    if persist:
        publish_run(case, result)
    return result


def publish_run(case, result):
    sid = case["id"]
    save(
        OUT / "traces" / f"{sid}.json",
        {k: v for k, v in result.items() if k != "started_ms"},
    )
    save(
        REPORT / "allure-results" / f"{sid}-result.json",
        dict(
            uuid=result["run_id"],
            historyId=sid,
            name=f"{sid} · {case['name']}",
            fullName=sid,
            status="passed" if result["status"] == "passed" else "failed",
            statusDetails={"message": "\n".join(result["errors"])},
            start=result["started_ms"],
            stop=result["started_ms"] + round(result["duration_ms"]),
            labels=[
                {"name": "suite", "value": "Scenario Gate"},
                {"name": "feature", "value": case["uc"]},
            ],
            steps=[{"name": s["name"], "status": s["status"]} for s in result["steps"]],
        ),
    )
