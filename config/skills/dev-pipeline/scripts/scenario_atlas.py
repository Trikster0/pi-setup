"""Join an explicit visual model to selected evidence, never to inferred business edges."""

import ast
import json
import re
from contextlib import chdir
from pathlib import Path

from scenario_spec import (
    OUT,
    REPORT,
    SCRIPTS,
    compile_spec,
    digest,
    mapping,
    read_json,
    require,
    snapshot,
)


def validate(model):
    """Both layouts describe the same graph. Visits, unlike nodes, may repeat."""
    nodes, entities, links = model["nodes"], model["entities"], model["links"]
    require(nodes and entities and model["title"], "Атлас: нужна карта и сущности")
    for key in [*nodes, *entities, *links]:
        require(
            isinstance(key, str)
            and key != "__proto__"
            and re.fullmatch(r"[a-zA-Z0-9_-]+", key),
            f"Неверный ID: {key}",
        )
    for key, node in nodes.items():
        require(
            node["form"] in ("state", "decision", "actor", "action")
            and node["title"]
            and isinstance(node["label"], list)
            and node["label"]
            and ("link" not in node or node["link"] in links),
            f"Неверный узел: {key}",
        )
    edges = None
    for layout in ("wide", "small"):
        frame = model["positions"][layout]
        points = [frame["size"], *frame["p"].values(), *frame["stages"]]
        if "note" in frame:
            points.append(frame["note"])
        require(
            all(len(p) == 2 and all(type(x) in (float, int) for x in p) for p in points)
            and isinstance(frame["dividers"], list)
            and frame["p"].keys() == nodes.keys()
            and len(frame["stages"]) == len(model["stages"]),
            f"Неполная разметка: {layout}",
        )
        current = set()
        for a, b, path, *label in frame["edges"]:
            require(
                a in nodes
                and b in nodes
                and isinstance(path, str)
                and len(label) in (0, 3)
                and (a, b) not in current,
                f"Неверное ребро: {a} → {b}",
            )
            current.add((a, b))
        require(
            edges is None or current == edges, "Разные связи на узком и широком экране"
        )
        edges = current
    for key, entity in entities.items():
        path = entity["path"]
        require(
            entity["label"] and isinstance(path, list) and path,
            f"Пустой маршрут: {key}",
        )
        previous = None
        for visit in path:
            node, sep, link = visit.partition(":")
            require(
                node in nodes and (not sep or link in links), f"Неверный узел: {visit}"
            )
            require(
                not previous or (previous, node) in edges,
                f"Нет ребра {previous} → {node}",
            )
            previous = node


def excerpt(path, symbol, line, sha):
    raw = path.read_bytes()
    require(digest(raw) == sha, f"Файл изменился после проверки: {path.name}")
    # Match physical Python lines; splitlines() also splits form feeds in comments.
    source = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    for stmt in ast.walk(ast.parse(source)):
        if (
            isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef))
            and stmt.name == symbol.split(".")[-1]
            and (
                stmt.lineno == line
                or (stmt.decorator_list and stmt.decorator_list[0].lineno == line)
            )
        ):
            return source.split("\n")[line - 1 : min(stmt.end_lineno, line + 39)]
    return []


def current_run(case, sid, version):
    run = case["run"]
    return (
        case["id"] == run.get("id") == sid
        and case["status"] == run.get("status") == "passed"
        and run.get("version") == version
    )


def observed_call(op, run, project, sources):
    """A scenario-wide list of calls is not a step-to-code mapping."""
    symbol = op.get("code.function.name")
    if not symbol:
        return None
    matches = {
        (path, line)
        for path, name, line in run["calls"]
        if name == symbol
        and path == op.get("code.file.path", path)
        and str(line) == str(op.get("code.line.number", line))
    }
    if len(matches) != 1:
        return None
    path, line = matches.pop()
    root, manifest, files = project
    if path not in files or type(line) is not int or line < 1:
        return None
    result = dict(symbol=symbol, file=path, line=line)
    result["cases"] = [
        sid
        for sid, case in manifest["scenarios"].items()
        if current_run(case, sid, manifest["version"])
        and [path, symbol, line] in case["run"]["calls"]
    ]
    if root / path in sources:
        result["lines"] = excerpt(root / path, symbol, line, files[path])
    return result


def evidence(link, projects, sources):
    name = link.get("project", "project")
    require(name in projects, f"Укажите --atlas-project {name}=DIR")
    project = projects[name]
    _, manifest, _ = project
    sid, rule, index = link["case"], link["rule"], link["step"]
    require(sid in manifest["scenarios"], f"{name}: нет сценария {sid}")
    case = manifest["scenarios"][sid]
    require(
        case["id"] == sid
        and rule in case["requirements"]
        and type(index) is int
        and 1 <= index <= len(case["steps"]),
        f"{name}/{sid}: неверная привязка",
    )
    expected = case["steps"][index - 1]
    require(
        expected == {"type": "Action", "text": link["when"]},
        f"{name}/{sid}: изменился шаг {index}",
    )
    result = dict(
        project=name,
        case=sid,
        rule=rule,
        text=case["requirements"][rule],
        title=case["name"],
        status=case["status"],
        index=index,
        step=expected["text"],
        operations=[],
    )
    run = case["run"]
    if case["status"] != "passed":
        return result
    if not current_run(case, sid, manifest["version"]):
        result["status"] = "stale"
        return result
    # Match the entire ordered step sequence, not the first matching step name.
    spans = run.get("spans", [])
    roots = [s for s in spans if s["kind"] == "scenario"]
    steps = [s for s in spans if s["kind"] == "step"]
    ids = {s.get("span_id") for s in spans}
    if (
        len(roots) != 1
        or roots[0]["name"] != sid
        or not run.get("trace_id")
        or len(ids) != len(spans)
        or not all(ids)
        or any(
            s.get("trace_id") != run["trace_id"]
            or s.get("spec.scenario_id", sid) != sid
            for s in spans
        )
        or any(s.get("parent") != roots[0]["span_id"] for s in steps)
        or [s["name"] for s in steps] != [s["text"] for s in case["steps"]]
    ):
        return result
    parent = steps[index - 1]["span_id"]
    result.update(trace=run["trace_id"], parent=parent)
    for span in spans:
        if span["kind"] == "operation" and span.get("parent") == parent:
            result["operations"].append(
                dict(
                    id=span["span_id"],
                    name=span["name"],
                    before=span.get("state.from"),
                    after=span.get("state.to"),
                    code=observed_call(span, run, project, sources),
                )
            )
    return result


def render(model, projects, sources):
    validate(model)
    data = {
        key: model[key] for key in ("title", "stages", "positions", "nodes", "entities")
    }
    data["links"] = {
        key: evidence(link, projects, sources) for key, link in model["links"].items()
    }
    data["warnings"] = [
        name for name, (_, manifest, _) in projects.items() if manifest["errors"]
    ]
    template = (SCRIPTS / "scenario_atlas.html").read_text(encoding="utf-8")
    return template.replace(
        "/*DATA*/", json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
    )


def export(data, files, model, projects, sources):
    # Only CLI arguments can select directories or source files, never the model.
    inputs = {"project": (Path.cwd(), data, files)}
    for item in projects:
        name, sep, folder = item.partition("=")
        require(
            sep and folder and re.fullmatch(r"[\w-]+", name) and name not in inputs,
            "Нужен уникальный --atlas-project NAME=DIR",
        )
        with chdir(folder):
            manifest = read_json(OUT / "scenario-manifest.json")
            require(manifest, f"{name}: сначала выполните verify")
            version, hashes = snapshot(compile_spec(manifest["version"]["change"])[0])
            require(
                manifest["version"] == version,
                f"{name}: отчёт устарел, повторите verify",
            )
            inputs[name] = (Path.cwd(), manifest, hashes)
    allowed = set()
    for path in sources:
        resolved = path.resolve(strict=True)
        require(
            resolved.suffix == ".py"
            and resolved.is_file()
            and not path.is_symlink()
            and any(
                resolved.is_relative_to(root)
                and str(resolved.relative_to(root)) in hashes
                for root, _, hashes in inputs.values()
            ),
            f"Нужен исходный .py из проверенного проекта: {path}",
        )
        allowed.add(resolved)
    html = render(mapping(model), inputs, allowed)
    (REPORT / "scenario-atlas.html").write_text(html, encoding="utf-8")
    return html
