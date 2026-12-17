"""Freeze executable evidence separately from its external approval."""

import json
import os
import re
from pathlib import Path

from scenario_spec import LOCK, OUT, digest, read_json, require, save


def freeze(cases, version, previous, existing, *, api=None):
    reasons = {}
    for entry in existing:
        sid, _, reason = entry.partition("=")
        require(
            sid in cases and sid not in reasons and reason.strip(),
            "Укажите --existing SC-n=обоснование для существующего поведения",
        )
        reasons[sid] = reason.strip()
    retired = set(previous.get("retired", [])) | (
        set(previous.get("scenarios", [])) - cases.keys()
    )
    require(
        not retired.intersection(cases), "Запрещено повторно использовать удалённый ID"
    )
    evidence = {}
    for sid, case in cases.items():
        run = read_json(OUT / "traces" / f"{sid}.json", {})
        require(
            run.get("version") == version and run.get("id") == sid and run.get("test"),
            f"{sid}: сначала выполните run на текущих входных данных",
        )
        if case.get("operation"):
            require(
                run.get("http", {}).get("status") == "passed",
                f"{sid}: исходный прогон не подтвердил HTTP; это не RED на Then",
            )
        steps = run["steps"]
        expected = case["steps"][: len(steps)]
        require(
            steps and [s["name"] for s in steps] == [s["text"] for s in expected],
            f"{sid}: шаги не соответствуют контракту",
        )
        if sid in reasons:
            require(
                run["status"] == "passed" and len(steps) == len(case["steps"]),
                f"{sid}: для существующего поведения требуется PASS",
            )
            proof = dict(kind="existing", reason=reasons[sid])
        else:
            require(
                run["status"] == "failed"
                and expected[-1]["type"] == "Outcome"
                and steps[-1].get("error") == "AssertionError"
                and steps[-1]["status"] == "failed"
                and all(s["status"] == "passed" for s in steps[:-1]),
                f"{sid}: нужен RED на Then или --existing SC-n=обоснование для уже работающего поведения",
            )
            proof = dict(kind="red", step=steps[-1]["name"])
        evidence[sid] = dict(
            **proof,
            test=run["test"],
            code=version["code"],
            environment=version["environment"],
        )
        if case.get("operation"):
            evidence[sid].update(
                operation=case["operation"], http=run["http"]["exchanges"]
            )
    save(
        LOCK,
        dict(
            contract=version["contract"],
            scenarios=sorted(cases),
            retired=sorted(retired),
            evidence=evidence,
            **({"api": api} if api is not None else {}),
        ),
    )


def candidate(cases, version, lock):
    require(
        lock.get("contract") == version["contract"]
        and lock.get("scenarios") == sorted(cases),
        "Контракт изменён. Выполните run, freeze и отдельное одобрение.",
    )
    require(
        lock.get("evidence", {}).keys() == cases.keys(),
        "Нет доказательств QA, повторите freeze",
    )
    if "api_inputs" in version:
        api = lock.get("api", {})
        require(
            api.get("inputs") == version["api_inputs"]
            and isinstance(api.get("operations"), dict)
            and isinstance(api.get("expected"), dict)
            and "openapi.json" in api["expected"],
            "Типы, инструменты или манифест TypeSpec изменились; повторите freeze",
        )
    else:
        require("api" not in lock, "Удалён профиль TypeSpec одобренного контракта")
    for sid, entry in lock["evidence"].items():
        require(
            entry.get("code")
            and entry.get("test")
            and entry.get("environment")
            and (
                (entry["kind"] == "red" and entry.get("step"))
                or (entry["kind"] == "existing" and entry.get("reason", "").strip())
            ),
            f"{sid}: не подтверждён RED или исходная проверка",
        )
        if cases[sid].get("operation"):
            require(
                entry.get("operation") == cases[sid]["operation"]
                and bool(entry.get("http")),
                f"{sid}: нет подтверждённых HTTP-обменов исходного QA",
            )
    data = LOCK.read_bytes()
    require(json.loads(data) == lock, "Контракт изменён во время проверки")
    return dict(**lock, sha256=digest(data))


def approval(change, pi):
    if pi:
        state = read_json(Path(".pi/pipeline-state.json"), {})
        require(state.get("task") == change and change, "Задача Pi изменилась")
        return state.get("scenarioApproval")
    return os.environ.get("PI_SCENARIO_APPROVAL")


def archive_retired(cases):
    # Keep retired evidence out of the current CI artifacts without destroying it.
    for directory, pattern, suffix in [
        (OUT / "traces", "*.json", ".json"),
        (Path("reports/execution"), "*.mmd", ".mmd"),
        (Path("reports/allure-results"), "*-result.json", "-result.json"),
    ]:
        for path in directory.glob(pattern):
            sid = path.name.removesuffix(suffix)
            if re.fullmatch(r"SC-\d+", sid) and sid not in cases:
                dst = (
                    Path(".pi/scenario-archive") / digest(path.read_bytes()) / path.name
                )
                dst.parent.mkdir(parents=True, exist_ok=True)
                path.replace(dst)
