"""Compile the project contract, resolve UC deltas and fingerprint gate inputs."""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from importlib.metadata import distributions
from pathlib import Path

import yaml
from gherkin.parser import Parser
from gherkin.pickles.compiler import Compiler
from spec_check import parse_base, parse_delta
from spec_merge import merge_capability

CONTRACT_PROFILE = "typespec-python-v1"
SPEC = Path("spec")
LOCK = SPEC / "scenarios.lock.json"
OUT = Path("verification")
REPORT = Path("reports")
SCRIPTS = Path(__file__).resolve().parent


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def read_json(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(data):
    return digest(json.dumps(data, sort_keys=True).encode())


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        require(
            len(result) == len(node.value),
            f"Повтор ключа YAML, строка {node.start_mark.line + 1}",
        )
        return result


def mapping(path):
    value = yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)
    require(isinstance(value, dict), f"{path}: нужен словарь")
    return value


def use_cases(change):
    files = {p.name: p.read_text(encoding="utf-8") for p in SPEC.glob("*.md")}
    if change:
        require(
            re.fullmatch(r"[\w.-]+", change) and change not in (".", ".."),
            "Некорректное имя изменения",
        )
        for p in (SPEC / "changes" / change).glob("*.md"):
            if p.name in ("intent.md", "decisions.md"):
                continue
            blocks, errors = parse_delta(p.read_text(encoding="utf-8"), p)
            files[p.name], conflicts = merge_capability(files.get(p.name, ""), blocks)
            require(not (errors + conflicts), "\n".join(errors + conflicts))
    refs = {}
    for name, text in files.items():
        for uc, (title, lines) in parse_base(text).items():
            for line in lines:
                if line.startswith("- **Gherkin**:"):
                    for sid in line.split(":", 1)[1].split(","):
                        sid = sid.strip()
                        require(
                            sid not in refs and re.fullmatch(r"SC-\d+", sid),
                            f"{name}: неверная или повторная ссылка {sid}",
                        )
                        refs[sid] = (uc, title, name)
    return refs, fingerprint(files)


def validate_rule(key, rule):
    require(
        isinstance(rule, dict)
        and rule
        and not set(rule) - {"required", "forbidden", "count", "before", "transitions"},
        f"{key}: неизвестное или пустое правило",
    )
    for kind, values in rule.items():
        if kind == "count":
            require(
                isinstance(values, dict)
                and values
                and all(type(v) is int and v >= 0 for v in values.values()),
                f"{key}: count",
            )
        else:
            require(isinstance(values, list) and values, f"{key}: {kind}")
        for value in values:
            if kind in ("before", "transitions"):
                require(
                    isinstance(value, list)
                    and len(value) == 2
                    and all(isinstance(s, str) and s.strip() for s in value),
                    f"{key}: нужна пара",
                )
            else:
                require(isinstance(value, str) and value.strip(), f"{key}: имя события")


def violations(rule, spans):
    spans = [s for s in spans if s.get("kind") == "operation"]
    if not spans:
        return ["нет телеметрии бизнес-операций"]
    names = [s["name"] for s in spans]
    errors = []
    for name in rule.get("required", []):
        if name not in names:
            errors.append(f"нет события {name}")
    for name in rule.get("forbidden", []):
        if name in names:
            errors.append(f"запрещено {name}")
    for name, n in rule.get("count", {}).items():
        if names.count(name) != n:
            errors.append(f"{name}: ожидалось {n}, получено {names.count(name)}")
    for a, b in rule.get("before", []):
        if a not in names or b not in names or names.index(a) >= names.index(b):
            errors.append(f"нарушен порядок {a} → {b}")
    for a, b in rule.get("transitions", []):
        if not any(s.get("state.from") == a and s.get("state.to") == b for s in spans):
            errors.append(f"нет перехода {a} → {b}")
    return errors


def scenario_tags(children):
    for child in children:
        if "scenario" in child:
            scenario = child["scenario"]
            yield scenario["id"], [tag["name"][1:] for tag in scenario["tags"]]
        if "rule" in child:
            yield from scenario_tags(child["rule"]["children"])


def compile_spec(change=None):
    config = mapping(SPEC / "scenarios.yaml")
    require(
        config.get("runner") in ("python", "rust")
        and isinstance(config.get("environment"), str)
        and config["environment"].strip(),
        "Укажите runner (python/rust) и environment",
    )
    require(
        not set(config) - {"runner", "environment", "environment_keys", "contracts"},
        "Неизвестный параметр сценариев",
    )
    if "contracts" in config:
        require(
            config["contracts"] == CONTRACT_PROFILE and config["runner"] == "python",
            f"contracts: поддерживается только {CONTRACT_PROFILE} с runner: python",
        )
    elif LOCK.is_file():
        require(
            "api" not in read_json(LOCK),
            "Из одобренного контракта удалён профиль TypeSpec (contracts)",
        )
    keys = config.get("environment_keys", [])
    require(
        isinstance(keys, list)
        and all(
            isinstance(k, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", k)
            for k in keys
        )
        and len(keys) == len(set(keys)),
        "environment_keys должен содержать уникальные имена переменных",
    )
    refs, effective = use_cases(change)
    config["effective"] = effective
    config["change"] = (
        change if change and (SPEC / "changes" / change).is_dir() else None
    )
    reqs = re.findall(
        r"^## (REQ-\d+) (.+)$",
        (SPEC / "requirements.md").read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    require(reqs and len(dict(reqs)) == len(reqs), "Нужны уникальные ## REQ-n")
    rules = mapping(SPEC / "invariants.yaml")
    for key, rule in rules.items():
        require(re.fullmatch(r"INV-\d+", key), f"Неверный ID {key}")
        validate_rule(key, rule)
    cases = {}
    for path in sorted((SPEC / "features").rglob("*.feature")):
        doc = Parser().parse(path.read_text(encoding="utf-8"))
        doc["uri"] = str(path)
        pickles = Compiler().compile(doc)
        direct = (
            dict(scenario_tags(doc["feature"]["children"]))
            if config.get("contracts") and pickles
            else {}
        )
        require(pickles, f"{path}: нет исполняемых сценариев")
        for case in pickles:
            tags = [t["name"][1:] for t in case["tags"]]
            where = f"{path}:{case['location']['line']}"
            require(len(set(tags)) == len(tags), f"{where}: тег повторён")

            def ids(prefix):
                group = [tag for tag in tags if tag.startswith(prefix + "-")]
                require(
                    all(re.fullmatch(prefix + r"-\d+", t) for t in group),
                    f"{where}: неверный {prefix}",
                )
                return group

            require(
                len(ids("SC")) == len(ids("UC")) == 1 and ids("REQ"),
                f"{where}: нужны @SC-n @UC-n @REQ-n",
            )
            sid, uc = ids("SC")[0], ids("UC")[0]
            require(
                sid not in cases, f"{where}: повтор {sid} (один ID на каждый пример)"
            )
            require(
                sid in refs and refs[sid][0] == uc,
                f"{where}: нет ссылки на {sid} в {uc}",
            )
            require(
                set(ids("REQ")) <= dict(reqs).keys()
                and set(ids("INV")) <= rules.keys(),
                f"{where}: неизвестный REQ или INV",
            )
            require(
                bool(ids("BUG")) == ("regression" in tags),
                f"{where}: укажите @BUG-n и @regression вместе",
            )
            phases = [s["type"] for s in case["steps"]]
            require(
                case["name"].strip()
                and list(dict.fromkeys(phases)) == ["Context", "Action", "Outcome"]
                and phases
                == sorted(phases, key=["Context", "Action", "Outcome"].index),
                f"{where}: ожидаются Given, When, Then",
            )
            if config.get("contracts"):
                own = [
                    tag
                    for ast_id in case["astNodeIds"]
                    for tag in direct.get(ast_id, [])
                    if tag.startswith("OP-")
                ]
                inherited = [tag for tag in tags if tag.startswith("OP-")]
                api = path.is_relative_to(SPEC / "features/api")
                require(
                    (
                        api
                        and own == inherited
                        and len(own) == 1
                        and re.fullmatch(r"OP-[A-Za-z][A-Za-z0-9_]{0,100}", own[0])
                    )
                    or (not api and not inherited),
                    f"{where}: нужен ровно один прямой @OP-operationId на API-сценарии, вне API OP запрещён",
                )
            cases[sid] = dict(
                id=sid,
                name=case["name"],
                uc=uc,
                goal=refs[sid][1],
                capability=refs[sid][2],
                requirements={k: dict(reqs)[k] for k in ids("REQ")},
                invariants={k: rules[k] for k in ids("INV")},
                bugs=ids("BUG"),
                file=str(path),
                line=case["location"]["line"],
                content_hash=digest(path.read_bytes()),
                steps=[{"type": s["type"], "text": s["text"]} for s in case["steps"]],
            )
            if config.get("contracts") and api:
                cases[sid]["operation"] = own[0][3:]
    require(
        cases and cases.keys() == refs.keys(),
        f"Отсутствуют сценарии {sorted(refs.keys() - cases.keys())}",
    )
    for field, keys in (("requirements", dict(reqs)), ("invariants", rules)):
        missing = set(keys).difference(*(c[field] for c in cases.values()))
        require(not missing, f"Нет сценариев для {sorted(missing)}")
    return config, cases


def git(*args):
    return subprocess.run(
        ["git", *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def snapshot(config):
    files = {}
    ignored = {
        ".git",
        ".pi",
        ".venv",
        "venv",
        "target",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
    }
    for root, dirs, names in os.walk("."):
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in ignored
            and not (root == "." and d in ("reports", "verification"))
        )
        if config.get("contracts"):
            for name in dirs:
                path = Path(root) / name
                require(
                    not path.is_symlink(),
                    f"Ссылка запрещена в профиле TypeSpec: {path}",
                )
        for name in sorted(names):
            p = Path(root) / name
            if name in (".DS_Store", ".coverage") or p == LOCK or p.suffix == ".pyc":
                continue
            if config.get("contracts"):
                require(not p.is_symlink(), f"Ссылка запрещена в профиле TypeSpec: {p}")
            if p.is_file():
                with p.open("rb") as stream:
                    files[str(p)] = hashlib.file_digest(stream, "sha256").hexdigest()
    contract = {
        k: v
        for k, v in files.items()
        if k.startswith(("spec/", "tests/scenarios/"))
        or Path(k).name
        in {"conftest.py", "pytest.ini", "pyproject.toml", "Cargo.toml", "Cargo.lock"}
    }
    try:
        commit = git("rev-parse", "HEAD")
    except (OSError, subprocess.CalledProcessError):
        commit = None
    env = [
        config["environment"],
        {key: os.environ.get(key) for key in config.get("environment_keys", [])},
        sys.version,
        platform.platform(),
        platform.machine(),
        sorted((d.metadata["Name"] or "", d.version) for d in distributions()),
        {p.name: digest(p.read_bytes()) for p in SCRIPTS.glob("scenario*.py")},
    ]
    if config["runner"] == "rust":
        env.append(subprocess.check_output(["rustc", "-Vv"], text=True))
    api_state = {}
    contract_parts = [config["change"], config["effective"], contract]
    if config.get("contracts"):
        from scenario_contract import inputs

        api_state["api_inputs"] = inputs(files)
        contract_parts.append(api_state["api_inputs"])
    return dict(
        commit=commit,
        code=fingerprint(files),
        change=config["change"],
        effective=config["effective"],
        contract=fingerprint(contract_parts),
        environment=fingerprint(env),
        **api_state,
    ), files
