"""Static local imports and observed runtime calls. Impact only prioritizes local runs."""

import ast
import json
import re
from pathlib import Path

from scenario_spec import OUT, REPORT, SCRIPTS, read_json, save
from scenario_symbols import changed_functions, python_symbols, rust_index


def graph(files):
    edges = set()
    incomplete = []
    symbols = rust_index(files, edges, incomplete)
    for path in files:
        if not path.endswith(".py"):
            continue
        source = Path(path).read_text(encoding="utf-8")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            incomplete.append(path)
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [n.name for n in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    incomplete.append(path)
                modules = [node.module or ""] + [
                    ".".join(filter(None, [node.module, n.name])) for n in node.names
                ]
            elif isinstance(node, ast.Call) and getattr(
                node.func, "attr", getattr(node.func, "id", "")
            ) in ("__import__", "import_module", "exec", "eval"):
                incomplete.append(path)
                continue
            else:
                continue
            for mod in modules:
                for base in ("", "src/"):
                    for suffix in (".py", "/__init__.py"):
                        target = base + mod.replace(".", "/") + suffix
                        if target in files and target != path:
                            edges.add((path, target))
        symbols[path] = python_symbols(tree)
    return sorted(edges), sorted(set(incomplete)), symbols


def impact(cases, files):
    baseline = read_json(OUT / "baseline.json")
    full = sorted(cases)
    if not baseline:
        return dict(scenarios=full, reason="нет полного прогона")
    old = baseline["files"]
    changed = {k for k in files.keys() | old.keys() if files.get(k) != old.get(k)}
    edges, incomplete, symbols = graph(files)
    if (
        incomplete
        or baseline["incomplete"]
        or not changed
        or any(
            not p.endswith((".py", ".rs"))
            or p not in old
            or p not in files
            or p.endswith(
                ("conftest.py", "__init__.py", "settings.py", "build.rs", "config.py")
            )
            for p in changed
        )
    ):
        return dict(
            scenarios=full,
            reason="общий контракт, новый файл или неполный граф",
            files=sorted(changed),
        )
    selected = set()
    changed_symbols = {}
    for path in changed:
        functions = changed_functions(
            baseline.get("symbols", {}).get(path), symbols.get(path)
        )
        observed = baseline.get("observed", {})
        if functions:
            changed_symbols[path] = sorted(functions)
        if (
            functions
            and not path.startswith("tests/")
            and all(
                any(name in entries.get(path, []) for entries in observed.values())
                for name in functions
            )
        ):
            selected.update(
                sid
                for sid, entries in observed.items()
                if functions.intersection(entries.get(path, []))
            )
            # Unknown or uninstrumented callers still need the wider file analysis.
            if (
                all(entries.get(path) for entries in observed.values())
                and observed.keys() == cases.keys()
            ):
                continue
        affected = {path}
        while True:
            more = {a for a, b in edges + baseline["edges"] if b in affected} - affected
            if not more:
                break
            affected.update(more)
        hits = {
            sid
            for sid, owned in baseline["paths"].items()
            if affected.intersection(owned)
        }
        if not hits:
            return dict(scenarios=full, reason=f"неизвестны связи {path}")
        selected.update(hits)
    return dict(
        scenarios=sorted(selected),
        reason="изменённые функции, импорты и вызовы",
        symbols=changed_symbols,
        files=sorted(changed),
    )


def label(value):
    return re.sub(r"[^\w .()/+-]", " ", value)[:180]


def sequence(spans):
    rows = ["sequenceDiagram", "    participant P0 as Сценарий"]
    actors = {"Сценарий": "P0"}
    parents = {}
    for s in spans:
        if s["kind"] == "scenario":
            parents[s.get("span_id")] = "P0"
            continue
        name = s.get("component", "Приложение")
        if name not in actors:
            actors[name] = f"P{len(actors)}"
            rows.append(f"    participant {actors[name]} as {label(name)}")
        caller = parents.get(s.get("parent"), "P0")
        rows.append(
            f"    {caller}->>{actors[name]}: {label(s['name'])} ({s['duration_ns'] / 1e6:.2f} мс)"
        )
        if "span_id" in s:
            parents[s["span_id"]] = actors[name]
    return "\n".join(rows) + "\n"


def publish(cases, version, files, locked, full=False, contracts=None):
    entries = {}
    edges, incomplete, symbols = graph(files)
    paths = {}
    observed = {}
    links = []
    errors = list(contracts.get("errors", [])) if contracts else []
    if not locked:
        errors.append(
            "Нет одобрения текущего контракта или отсутствует scenarios.lock.json"
        )
    counts = {}
    for sid, c in cases.items():
        run = read_json(OUT / "traces" / f"{sid}.json", {})
        status = run.get("status", "missing")
        if run and (run.get("version") != version or run.get("id") != sid):
            status = "stale"
        counts[status] = counts.get(status, 0) + 1
        if status != "passed":
            errors.append(f"{sid} · {status} " + ", ".join(run.get("errors", [])))
        entries[sid] = dict(**c, status=status, run=run)
        paths[sid] = sorted(
            {p for p, _, _ in run.get("calls", [])}
            | {run.get("test", "").split("::")[0]}
        )
        observed[sid] = {}
        if status != "stale":
            edges.extend(run.get("edges", []))
            for path, symbol, _ in run.get("calls", []):
                observed[sid].setdefault(path, []).append(symbol)
        links.extend([[k, c["uc"]] for k in c["requirements"]])
        links.append([c["uc"], sid])
        if c.get("operation"):
            op = "OP-" + c["operation"]
            links.append([sid, op])
            if status != "stale":
                links.extend(
                    [
                        [op, f"{sid}:{run['run_id']}:HTTP-{row['index']}"]
                        for row in run.get("http", {}).get("exchanges", [])
                    ]
                )
        links.extend([[sid, k] for k in [*c["invariants"], *c["bugs"]]])
        if run.get("test") and status != "stale":
            links.extend([[sid, run["test"]], [run["test"], run["trace_id"]]])
            test_file = run["test"].split("::")[0]
            if test_file in files:
                links.append([run["test"], test_file])
            for path, symbol, line in run["calls"]:
                location = f"{path}:{line} {symbol}"
                links.extend([[run["trace_id"], location], [location, path]])
            links.extend(
                [
                    [run["trace_id"], s["component"]]
                    for s in run["spans"]
                    if "component" in s
                ]
            )
        diagram = REPORT / "execution" / f"{sid}.mmd"
        diagram.parent.mkdir(parents=True, exist_ok=True)
        diagram.write_text(sequence(run.get("spans", [])), encoding="utf-8")
    edges = sorted(set(map(tuple, edges)))
    arch = ["flowchart LR"]
    nodes = {
        p: f"N{i}" for i, p in enumerate(sorted({p for edge in edges for p in edge}))
    }
    for path, node in nodes.items():
        arch.append(f'  {node}["{label(path)}"]')
    arch.extend(f"  {nodes[a]} --> {nodes[b]}" for a, b in edges)
    (REPORT / "architecture.mmd").write_text("\n".join(arch) + "\n", encoding="utf-8")
    save(
        OUT / "traceability.json",
        dict(
            links=links + [list(e) for e in edges],
            dependencies=edges,
            incomplete=incomplete,
            **({"contracts": contracts} if contracts else {}),
        ),
    )
    if full and not errors:
        save(
            OUT / "baseline.json",
            dict(
                files=files,
                paths=paths,
                edges=edges,
                incomplete=incomplete,
                symbols=symbols,
                observed=observed,
            ),
        )
    confirmed = {i for c in cases.values() for i in c["invariants"]}
    for entry in entries.values():
        if entry["status"] != "passed":
            confirmed.difference_update(entry["invariants"])
    metrics = dict(
        total=len(cases),
        counts=counts,
        passed=counts.get("passed", 0),
        drift=sum(n for k, n in counts.items() if k != "passed"),
        executed=sum(
            bool(e["run"].get("test")) and e["status"] in ("failed", "passed")
            for e in entries.values()
        ),
        invariants=len({i for c in cases.values() for i in c["invariants"]}),
        confirmed_invariants=len(confirmed),
    )
    data = dict(
        version=version,
        scenarios=entries,
        metrics=metrics,
        errors=errors,
        **({"contracts": contracts} if contracts else {}),
    )
    save(OUT / "coverage.json", metrics)
    save(OUT / "scenario-manifest.json", data)
    save(
        REPORT / "consistency-report.json",
        dict(
            metrics=metrics,
            errors=errors,
            version=version,
            **({"contracts": contracts} if contracts else {}),
        ),
    )
    html = (SCRIPTS / "scenario.html").read_text(encoding="utf-8")

    (REPORT / "scenario-report.html").write_text(
        html.replace(
            "/*DATA*/", json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
        ),
        encoding="utf-8",
    )
    return data
