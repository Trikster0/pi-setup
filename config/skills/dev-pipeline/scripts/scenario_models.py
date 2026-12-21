"""Finite model checking and replay. Project Python is trusted, not sandboxed."""

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any

from scenario_spec import OUT, model_path, read_json, require, save


def canonical(value):
    """Reject Python-only values instead of silently coercing them to JSON."""
    if type(value) is dict:
        require(all(type(k) is str for k in value), "JSON: ключ должен быть строкой")
        for item in value.values():
            canonical(item)
    elif type(value) is list:
        for item in value:
            canonical(item)
    else:
        require(
            type(value) in (str, int, float, bool, type(None))
            and (type(value) is not float or math.isfinite(value)),
            "Нужно JSON-значение без NaN/Infinity",
        )
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def clone(value):
    return json.loads(canonical(value))


def load(name, path):
    resolved = model_path(path)
    module = ModuleType(name)
    module.__file__ = str(resolved)
    sys.modules[name] = module
    # Read the revalidated source directly, without stale timestamp bytecode.
    exec(compile(resolved.read_bytes(), module.__file__, "exec"), module.__dict__)  # noqa: S102 -- explicitly trusted project Python
    return module


def check_model(entry):
    result: dict[str, Any] = {
        "status": "failed",
        "states": 0,
        "transitions": 0,
        "rules": 0,
        "errors": [],
    }
    context: dict[str, Any] = {"path": [], "step": 0}
    try:
        model = load("behavior_model", entry["model"])
        initial = clone(model.INITIAL)
        actions: list[Any] = model.ACTIONS
        rules: list[dict[str, Any]] = model.RULES
        require(type(actions) is list and actions, "ACTIONS: нужен непустой список")
        require(
            len({canonical(a) for a in actions}) == len(actions),
            "ACTIONS: повтор действия",
        )
        require(type(rules) is list and rules, "RULES: нужен непустой список")
        ids = []
        for rule in rules:
            require(
                type(rule) is dict
                and rule.keys() == {"id", "when", "apply"}
                and isinstance(rule["id"], str)
                and rule["id"].strip()
                and callable(rule["when"])
                and callable(rule["apply"]),
                "RULES: нужны id, when(state, action), apply(state, action)",
            )
            ids.append(rule["id"])
        require(len(set(ids)) == len(ids), "RULES: повтор ID")
        result["rules"] = len(rules)
        limits = {"states": 1000, "transitions": 10000, **entry.get("limits", {})}
        # Each node retains one shortest BFS path; alternate histories are not proved.
        nodes = [(initial, [])]
        seen = {canonical(initial)}
        used = set()
        edges = []
        result["states"] = 1
        for state, prefix in nodes:
            for action in actions:
                path = [edge[0] for edge in prefix] + [action]
                context = {
                    "path": clone(path),
                    "step": len(path),
                    "state": state,
                    "action": action,
                }
                require(
                    result["transitions"] < limits["transitions"],
                    "Превышен предел transitions",
                )
                matches: list[dict[str, Any]] = []
                for rule in rules:
                    matched = rule["when"](clone(state), clone(action))
                    require(
                        type(matched) is bool, f"{rule['id']}: when должен вернуть bool"
                    )
                    if matched:
                        matches.append(rule)
                context["rule_ids"] = [r["id"] for r in matches]
                require(matches, "Пропуск правил (gap)")
                require(len(matches) == 1, "Пересечение правил (overlap)")
                rule = matches[0]
                used.add(rule["id"])
                transition = rule["apply"](clone(state), clone(action))
                require(
                    type(transition) in (tuple, list) and len(transition) == 2,
                    f"{rule['id']}: apply должен вернуть (answer, next_state)",
                )
                answer, target = map(clone, transition)
                edge = (clone(action), answer, target)
                history = [*prefix, edge]
                edges.append(history)
                result["transitions"] += 1
                key = canonical(target)
                if key not in seen:
                    require(len(seen) < limits["states"], "Превышен предел states")
                    seen.add(key)
                    nodes.append((target, history))
                    result["states"] = len(seen)
        context = {"path": [], "step": 0, "rule_ids": sorted(set(ids) - used)}
        require(
            not context["rule_ids"],
            "Недостижимые правила (unreachable): не сработали ни на одной достижимой паре",
        )
        adapter = load("behavior_adapter", entry["adapter"])
        require(
            all(
                callable(getattr(adapter, name, None))
                for name in ("create", "apply", "snapshot")
            ),
            "Адаптер: нужны create, apply, snapshot",
        )
        for history in edges:
            app = adapter.create()
            context = {"path": [], "step": 0, "expected": {"snapshot": initial}}
            actual = clone(adapter.snapshot(app))
            context["actual"] = {"snapshot": actual}
            require(
                canonical(actual) == canonical(initial), "Начальный snapshot не совпал"
            )
            for step, (action, answer, target) in enumerate(history, 1):
                context = {
                    "path": clone([edge[0] for edge in history[:step]]),
                    "step": step,
                    "expected": {"answer": answer, "snapshot": target},
                }
                actual_answer = clone(adapter.apply(app, clone(action)))
                actual_state = clone(adapter.snapshot(app))
                context["actual"] = {"answer": actual_answer, "snapshot": actual_state}
                require(
                    canonical(answer) == canonical(actual_answer),
                    "Ответ приложения не совпал",
                )
                require(
                    canonical(target) == canonical(actual_state),
                    "Snapshot приложения не совпал",
                )
        result["status"] = "passed"
    except (Exception, SystemExit) as exc:  # noqa: BLE001 -- user code must fail closed
        result["errors"] = [f"{type(exc).__name__}: {exc}"]
        result["counterexample"] = context
    return result


def run_models(config, version):
    """Isolate each trusted model and its imports; no project code runs in the CLI."""
    for uc, entry in sorted(config.get("models", {}).items()):
        save(
            OUT / "models" / f"{uc}.json",
            {
                "id": uc,
                "version": version,
                "status": "failed",
                "errors": ["Проверка модели не завершена"],
            },
        )
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "result.json"
            env = dict(os.environ, PYTHONPYCACHEPREFIX=str(Path(tmp) / "bytecode"))
            proc = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), str(output)],
                input=json.dumps(entry),
                check=False,
                text=True,
                capture_output=True,
                env=env,
            )
            result = read_json(output, {})
            if proc.returncode or not result:
                result = {
                    "status": "failed",
                    "errors": [f"Процесс модели завершился: {proc.returncode}"],
                    "counterexample": {"path": [], "step": 0},
                }
            save(OUT / "models" / f"{uc}.json", dict(result, id=uc, version=version))


def model_results(config, version):
    entries, errors = {}, []
    for uc in sorted(config.get("models", {})):
        try:
            run = read_json(OUT / "models" / f"{uc}.json", {})
            status = run.get("status", "missing")
            if run and (run.get("id") != uc or run.get("version") != version):
                status = "stale"
        except (ValueError, AttributeError):
            run, status = {}, "failed"
        if status != "passed":
            errors.append(
                f"{uc} · модель {status}: " + ", ".join(run.get("errors", []))
            )
        entries[uc] = {"status": status, "run": run}
    return entries, errors


if __name__ == "__main__":
    sys.path.insert(0, str(Path.cwd()))
    save(Path(sys.argv[1]), check_model(json.load(sys.stdin)))
