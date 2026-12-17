"""Opt-in, pinned TypeSpec/OpenAPI/Python build. Never loads project tooling."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from scenario_spec import CONTRACT_PROFILE as PROFILE
from scenario_spec import (
    SCRIPTS,
    digest,
    fingerprint,
    mapping,
    read_json,
    require,
    save,
)

TOOLCHAIN = SCRIPTS / "typespec-tools"
CONTRACT = Path("spec/contracts")
SETTINGS = CONTRACT / "profile.yaml"
HTTP_CASES = Path("tests/scenarios/http-cases.yaml")
GENERATED = Path("generated")
PI_DIR = Path(".pi")
PENDING = PI_DIR / "typespec-codegen.pending.json"
METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
OASDIFF = "1.45.0"


def secure_path(path):
    require(
        not path.is_absolute() and ".." not in path.parts, "Недопустимый путь профиля"
    )
    q = Path()
    for component in path.parts:
        q /= component
        require(not q.is_symlink(), f"Ссылка запрещена в профиле TypeSpec: {q}")
    return path


def profile():
    data = mapping(secure_path(SETTINGS))
    require(
        set(data) <= {"package", "release", "baseline_id"},
        f"{SETTINGS}: неизвестная настройка",
    )
    require(
        isinstance(data.get("package"), str)
        and re.fullmatch(r"[a-z][a-z0-9_]{0,62}", data["package"]),
        f"{SETTINGS}: нужен package с именем Python-пакета",
    )
    require(
        data.get("release") in ("first-release", "update"),
        f"{SETTINGS}: release должен быть first-release или update",
    )
    if data["release"] == "update":
        require(
            isinstance(data.get("baseline_id"), str)
            and re.fullmatch(r"[\w.-]{1,100}", data["baseline_id"], re.ASCII),
            f"{SETTINGS}: нужен baseline_id предыдущего выпуска",
        )
    else:
        require(
            "baseline_id" not in data, f"{SETTINGS}: у первого выпуска нет baseline_id"
        )
    return data


def trusted_baseline(settings):
    path, sha = (
        os.environ.get("PI_TYPESPEC_BASELINE"),
        os.environ.get("PI_TYPESPEC_BASELINE_SHA256"),
    )
    decision = os.environ.get("PI_TYPESPEC_RELEASE")
    if settings["release"] == "first-release":
        require(
            decision == "first-release" and not (path or sha),
            "Первый выпуск требует отдельного PI_TYPESPEC_RELEASE=first-release, без предыдущего артефакта",
        )
        return {"status": "first-release"}, None
    require(
        not decision and path and sha and re.fullmatch(r"[0-9a-f]{64}", sha),
        "Для обновления нужны доверенные PI_TYPESPEC_BASELINE и PI_TYPESPEC_BASELINE_SHA256",
    )
    base = Path(path)
    require(
        base.is_absolute()
        and base.is_file()
        and not base.resolve().is_relative_to(Path.cwd()),
        "Доверенный OpenAPI должен лежать вне рабочей копии",
    )
    require(base.stat().st_size <= 16_000_000, "Доверенный OpenAPI превышает 16 МБ")
    raw = base.read_bytes()
    require(digest(raw) == sha, "SHA-256 доверенного OpenAPI не совпадает")
    return {"status": "baseline", "id": settings["baseline_id"], "sha256": sha}, raw


def tool_env(home):
    return {
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.defpath}",
        "HOME": str(home),
        "LANG": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONNOUSERSITE": "1",
        "RUFF_NO_CACHE": "true",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def installed_tool(command, display):
    path = shutil.which(command)
    require(path is not None, f"Установите закреплённый инструмент: {display}")
    return path


def run_tool(args, action, home, *, allow=(0,)):
    try:
        result = subprocess.run(
            args,
            cwd=home,
            capture_output=True,
            text=True,
            timeout=120,
            env=tool_env(home),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(
            f"{action}: инструмент не запустился или превысил таймаут"
        ) from exc
    require(
        result.returncode in allow,
        f"{action}: exit={result.returncode} · {result.stderr[:1600].strip()}",
    )
    return result


def source_files():
    secure_path(CONTRACT)
    result = {}
    for path in sorted(CONTRACT.rglob("*")):
        secure_path(path)
        if path.is_file() and path.suffix == ".tsp":
            result[path.relative_to(CONTRACT).as_posix()] = digest(path.read_bytes())
    require("main.tsp" in result, f"Нет {CONTRACT}/main.tsp")
    return result


def installed_versions(home, release):
    names = read_json(TOOLCHAIN / "package.json")["dependencies"]
    for name, expected in names.items():
        installed = read_json(TOOLCHAIN / "node_modules" / name / "package.json", {})
        require(
            installed.get("version") == expected,
            "Установите закреплённые npm-зависимости typespec-tools через npm ci",
        )
    pinned = re.findall(
        r"^([a-z0-9_.-]+)==([^\s;]+)",
        (TOOLCHAIN / "requirements.lock").read_text(),
        re.MULTILINE,
    )
    try:
        for name, expected in pinned:
            require(
                version(name) == expected,
                f"Нужен закреплённый {name}=={expected} из typespec-tools/requirements.lock",
            )
    except PackageNotFoundError as exc:
        raise ValueError(
            f"Установите профильный пакет {exc.name} из typespec-tools/requirements.lock"
        ) from exc
    node = installed_tool("node", "Node.js")
    result = dict(
        npm=names,
        python_packages=dict(pinned),
        python=sys.version.split()[0],
        node=run_tool([node, "--version"], "Node.js", home).stdout.strip(),
    )
    if release == "update":
        oasdiff = installed_tool("oasdiff", f"oasdiff {OASDIFF}")
        installed = run_tool([oasdiff, "--version"], "oasdiff", home).stdout.strip()
        require(installed.endswith(f" {OASDIFF}"), f"Нужен oasdiff {OASDIFF}")
        result["oasdiff"] = OASDIFF
    return result


def inputs(files):
    settings = profile()
    base, _ = trusted_baseline(settings)
    with tempfile.TemporaryDirectory() as work:
        toolchain = installed_versions(Path(work), settings["release"])
    toolchain["files"] = {
        p: digest((TOOLCHAIN / p).read_bytes())
        for p in (
            "emit.mjs",
            "install-oasdiff-linux.sh",
            "package.json",
            "package-lock.json",
            "requirements.lock",
        )
    }
    toolchain["checks"] = {
        p.name: digest(p.read_bytes()) for p in sorted(SCRIPTS.glob("scenario*.py"))
    }
    return dict(
        profile=PROFILE,
        settings=settings,
        baseline=base,
        toolchain=toolchain,
        sources=source_files(),
        quality=fingerprint({k: v for k, v in files.items() if k.startswith("tests/")}),
    )


def schema_ops(document):
    require(
        document.get("openapi") == "3.0.0" and isinstance(document.get("paths"), dict),
        "Профиль требует OpenAPI 3.0.0 JSON",
    )

    def references(value):
        if isinstance(value, dict):
            for k, v in value.items():
                if k == "$ref":
                    require(
                        isinstance(v, str) and v.startswith("#/"),
                        "Внешние $ref в OpenAPI запрещены",
                    )
                references(v)
        elif isinstance(value, list):
            for v in value:
                references(v)

    references(document)
    result = {}
    for path, methods in document["paths"].items():
        require(
            path.startswith("/") and not path.startswith("//"),
            "Недопустимый маршрут OpenAPI",
        )
        for method, operation in methods.items():
            if method not in METHODS:
                continue
            ident = operation.get("operationId")
            require(
                isinstance(ident, str)
                and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,100}", ident)
                and ident not in result,
                f"{method} {path}: нужен явный уникальный operationId",
            )
            result[ident] = {"method": method, "path": path}
    require(result, "В OpenAPI нет операций")
    return result


def compile_schema(work, source_map, *, test_override=None):
    src = work / "contracts"
    src.mkdir(parents=True)
    for rel, sha in source_map.items():
        data = secure_path(CONTRACT / rel).read_bytes()
        require(digest(data) == sha, f"Изменился вход TypeSpec: {rel}")
        dest = src / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(
            test_override if rel == "main.tsp" and test_override is not None else data
        )
    (work / "node_modules").symlink_to(
        TOOLCHAIN / "node_modules", target_is_directory=True
    )
    node = installed_tool("node", "Node.js")
    result = run_tool(
        [node, TOOLCHAIN / "emit.mjs", src, work / "out"], "Компиляция TypeSpec", work
    )
    path = work / "out/@typespec/openapi3/openapi.json"
    require(path.is_file() and not path.is_symlink(), "TypeSpec не выпустил OpenAPI")
    document = read_json(path)
    operations = schema_ops(document)
    require(
        operations == json.loads(result.stdout),
        "Операции TypeSpec и эмиттера не совпали",
    )
    return path, operations


def build_sdk(openapi, out, package, work):
    out.mkdir()
    shutil.copyfile(openapi, out / "openapi.json")
    cfg = work / "client-config.json"
    cfg.write_text(
        json.dumps({"package_name_override": package, "project_name_override": package})
    )
    run_tool(
        [
            sys.executable,
            "-m",
            "openapi_python_client",
            "generate",
            "--path",
            out / "openapi.json",
            "--config",
            cfg,
            "--meta",
            "none",
            "--fail-on-warning",
            "--output-path",
            out / package,
        ],
        "Генерация Python-клиента",
        work,
    )
    require(
        (out / package / "client.py").is_file(), "Генератор не создал Python-клиент"
    )
    modules = [
        p for p in (out / package / "api").rglob("*.py") if p.name != "__init__.py"
    ]
    require(
        len(modules) == len(schema_ops(read_json(openapi))),
        "SDK не содержит ровно один модуль на операцию OpenAPI",
    )


def manifest(root):
    require(
        not root.is_symlink() and (not root.exists() or root.is_dir()),
        f"Недопустимое дерево SDK: {root.name}",
    )
    files = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        require(not p.is_symlink(), f"Ссылка запрещена в сгенерированном дереве: {rel}")
        if p.is_dir():
            continue
        require(p.is_file(), f"Специальный файл в сгенерированном дереве: {rel}")
        if p.suffix == ".pyc" and "__pycache__" in rel.parts:
            continue
        files[rel.as_posix()] = digest(p.read_bytes())
    return files


def differences(expected, actual):
    return [
        {
            "path": k,
            "kind": (
                "extra"
                if k not in expected
                else "missing"
                if k not in actual
                else "changed"
            ),
        }
        for k in sorted(expected.keys() | actual.keys())
        if expected.get(k) != actual.get(k)
    ]


def check_artifact(expected):
    require(
        not secure_path(PENDING).exists(),
        "Есть незаконченная замена SDK: проверьте .pi/typespec-codegen.pending.json",
    )
    return differences(expected, manifest(secure_path(GENERATED)))


def compatibility(prepared, baseline_raw, work, case_data, *, old_sdk=False):
    trust = prepared["inputs"]["baseline"]
    if trust["status"] == "first-release":
        require(
            not any(c["baseline"] for c in case_data.values()),
            "Без предыдущего выпуска не должно быть baseline-сценариев",
        )
        return trust, None
    base_path = work / "baseline.json"
    base_path.write_bytes(baseline_raw)
    previous = schema_ops(json.loads(baseline_raw))
    selected = client_coverage(case_data, prepared["scenarios"], previous)
    tool = installed_tool("oasdiff", f"oasdiff {OASDIFF}")
    diff = run_tool(
        [
            tool,
            "breaking",
            base_path,
            prepared["openapi"],
            "--format",
            "json",
            "--fail-on",
            "WARN",
        ],
        "Сравнение OpenAPI",
        work,
        allow=(0, 1),
    )
    changed_ids = sorted(
        ident
        for ident, op in previous.items()
        if prepared["operations"].get(ident) != op
    )
    breaking = json.loads(diff.stdout or "[]")
    codes = sorted(
        {str(item.get("id", "breaking")) for item in breaking if isinstance(item, dict)}
    )
    require(
        diff.returncode == 0 and not changed_ids,
        "Несовместимый OpenAPI относительно "
        + trust["id"]
        + ": "
        + ", ".join(codes + changed_ids),
    )
    old = work / "old-client"
    if old_sdk:
        build_sdk(base_path, old, prepared["inputs"]["settings"]["package"], work)
    return {
        **trust,
        "status": "compatible",
        "scenarios": selected,
    }, old if old_sdk else None


def client_coverage(case_data, cases, previous):
    selected = [sid for sid, case in case_data.items() if case["baseline"]]
    seen = {
        cases[sid]["operation"]
        for sid in selected
        if any(
            200 <= x["status"] < 300 and not x.get("request_error")
            for x in case_data[sid]["exchanges"]
        )
    }
    require(
        seen >= previous.keys()
        and all(cases[sid]["operation"] in previous for sid in selected),
        "Для каждой прежней операции нужен положительный пример baseline: true; новые операции не помечайте baseline",
    )
    return sorted(selected)


@contextmanager
def prepare(cases, state, *, build=False, old_sdk=False):
    """All output here is scratch, except deliberate materialization by the caller."""
    from scenario_http import validate_cases

    with tempfile.TemporaryDirectory(prefix="pi-typespec-") as temp:
        work = Path(temp)
        openapi, operations = compile_schema(work / "first", state["sources"])
        document = read_json(openapi)
        qa = validate_cases(
            document, operations, cases, mapping(secure_path(HTTP_CASES))
        )
        info, raw = trusted_baseline(state["settings"])
        require(
            info == state["baseline"], "База совместимости изменилась во время сборки"
        )
        ctx = dict(
            inputs=state,
            operations=operations,
            openapi=openapi,
            document=document,
            cases=qa,
            scenarios=cases,
        )
        ctx["compatibility"], ctx["old_sdk"] = compatibility(
            ctx, raw, work, qa, old_sdk=old_sdk
        )
        if build:
            other, _ = compile_schema(work / "second", state["sources"])
            outputs = [work / "generated-a", work / "generated-b"]
            for schema, out in zip((openapi, other), outputs, strict=True):
                build_sdk(schema, out, state["settings"]["package"], work)
            expected = manifest(outputs[0])
            require(
                not differences(expected, manifest(outputs[1])),
                "Две чистые сборки TypeSpec/SDK не совпали",
            )
            ctx.update(output=outputs[0], expected=expected)
        yield ctx


def locked_contract(context):
    return dict(
        inputs=context["inputs"],
        operations=context["operations"],
        expected=context["expected"],
        compatibility=context["compatibility"],
    )


def materialize(context, approved, guard):
    """Replace only a clean trusted tree. Keep an on-disk recovery marker across crashes."""
    require(
        not secure_path(PENDING).exists(),
        "Незавершённая замена SDK: восстановите предыдущий комплект",
    )
    destination = secure_path(GENERATED)
    current = manifest(destination)
    new = approved["expected"]
    if current == new:
        guard()
        return "unchanged"
    trusted_old = approved.get("previous", {})
    if context["old_sdk"]:
        previous = manifest(context["old_sdk"])
    else:
        previous = {}
    require(
        not current or current == trusted_old or current == previous,
        "В generated/ посторонние файлы или ручные правки: проверьте дерево; ничего не перезаписано",
    )
    PI_DIR.mkdir(exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="typespec-write-", dir=PI_DIR))
    backup, incoming = stage / "previous", stage / "new"
    committed = pending = False
    try:
        shutil.copytree(context["output"], incoming)
        require(
            manifest(incoming) == new and manifest(destination) == current,
            "Комплект изменился перед публикацией",
        )
        guard()
        save(PENDING, dict(backup=backup.as_posix(), incoming=incoming.as_posix()))
        pending = True
        if destination.exists():
            destination.rename(backup)
        try:
            incoming.rename(destination)
            require(manifest(destination) == new, "Комплект не совпал после публикации")
            committed = True
        finally:
            if not committed:
                if destination.exists() and not incoming.exists():
                    destination.rename(incoming)
                if backup.exists():
                    backup.rename(destination)
            PENDING.unlink()
            pending = False
    finally:
        if not pending:
            shutil.rmtree(stage)
    return "generated"
