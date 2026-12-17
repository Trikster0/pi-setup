#!/usr/bin/env python3
"""Scenario gate CLI. Run from the application root."""

import argparse
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

from scenario_graph import impact, publish
from scenario_qa import approval, archive_retired, candidate, freeze
from scenario_runner import run_case
from scenario_spec import (
    LOCK,
    REPORT,
    compile_spec,
    read_json,
    require,
    snapshot,
)


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def generate(case, runner, bug):
    if bug:
        require(re.fullmatch(r"BUG-\d+", bug), "Укажите BUG-n")
        print(f"@{bug} @regression")
        print(f"# {case['file']}:{case['line']} · {case['id']}")
    if runner == "python":
        print("from pytest_bdd import given, when, then, scenarios")
        print(f'scenarios("../../{case["file"]}")\n')
    seen = set()
    for i, step in enumerate(case["steps"]):
        kind = {"Context": "given", "Action": "when", "Outcome": "then"}[step["type"]]
        text = json.dumps(step["text"], ensure_ascii=False)
        key = (kind, text)
        if key in seen:
            continue
        seen.add(key)
        name = case["id"].lower().replace("-", "_") + f"_{i}"
        if runner == "python":
            print(f"@{kind}({text})\ndef {name}():\n    raise NotImplementedError\n")
        else:
            print(f"#[{kind}({text})]\nfn {name}(_: &mut AppWorld) {{ todo!() }}\n")


def draft_regression(cases, sid, bug):
    """Render a reviewer's reproduction as a candidate, without overwriting the spec."""
    require(
        re.fullmatch(r"SC-\d+", sid or "") and re.fullmatch(r"BUG-\d+", bug or ""),
        "Укажите новый SC-n и --bug BUG-n",
    )
    findings = [
        f
        for path in Path(".pi/reviews").rglob("*.json")
        for f in read_json(path).get("findings", [])
        if f.get("bug") == bug and f.get("regression")
    ]
    require(len(findings) == 1, f"Нужна одна находка {bug} с полем regression")
    f = findings[0]
    draft = f["regression"]
    base = cases[draft["source"]]
    tags = [
        *base["requirements"],
        base["uc"],
        sid,
        *base["invariants"],
        bug,
        "regression",
    ]
    print(" ".join("@" + tag for tag in tags))
    for label, value in [
        ("Scenario:", f["issue"]),
        ("  Given", draft["given"]),
        ("  When", draft["when"]),
        ("  Then", draft["then"]),
    ]:
        require(
            isinstance(value, str) and value.strip() and len(value.splitlines()) == 1,
            "Нужна одна строка на шаг",
        )
        print(label, value)


def execute(
    action,
    sid=None,
    change=None,
    bug=None,
    existing=(),
    pi=False,
    atlas=None,
    pages=None,
):
    config, cases = compile_spec(change)
    if action == "regression" and sid not in cases:
        draft_regression(cases, sid, bug)
        return 0
    if sid:
        require(sid in cases, f"Неизвестный сценарий {sid}")
    if action == "list":
        emit({k: c["name"] for k, c in cases.items()})
        return 0
    if action == "validate":
        print(f"Проверено сценариев: {len(cases)}")
        return 0
    if action in ("get", "trace", "code", "generate", "regression", "run"):
        require(sid in cases, "Укажите SC-n")
        if action == "get":
            emit(cases[sid])
            return 0
        if action in ("generate", "regression"):
            require(action != "regression" or bug, "Укажите --bug BUG-n")
            generate(cases[sid], config["runner"], bug)
            return 0
    version, files = snapshot(config)
    lock = read_json(LOCK, {})
    if action == "freeze":
        freeze(cases, version, lock, existing)
        emit(candidate(cases, version, read_json(LOCK)))
        return 0
    if action == "impact":
        emit(impact(cases, files))
        return 0
    if action == "review":
        emit(candidate(cases, version, lock))
        return 0
    approved = approval(change, pi)
    try:
        reviewed = candidate(cases, version, lock)
        require(
            approved and approved == reviewed["sha256"],
            "Нет независимого одобрения текущего lock. Сверьте SHA-256 через review.",
        )
        locked = True
    except ValueError:
        if action in ("verify", "ready"):
            raise
        locked = False
    if action == "ready":
        # Pi calls ready only at the architecture -> implementation boundary.
        # Later verification must allow the implementation to change this hash.
        if pi:
            require(
                all(item["code"] == version["code"] for item in lock["evidence"].values()),
                "Файлы изменены после freeze до implementation. Сверьте изменения с исходным прогоном QA.",
            )
        print("QA: критерии одобрены", approved)
        return 0
    if action in ("run", "verify"):
        selected = [sid] if action == "run" else sorted(cases)
        for key in selected:
            run = run_case(config, cases[key], version)
            print(key, run["status"], *run["errors"], flush=True)
        current, _ = snapshot(compile_spec(change)[0])
        require(
            current == version and lock == read_json(LOCK, {}),
            "Входные данные изменились во время запуска",
        )
        if action == "verify":
            require(
                approval(change, pi) == candidate(cases, version, lock)["sha256"],
                "Одобрение изменилось при выполнении",
            )
            archive_retired(cases)
    if action == "serve" and atlas:
        pages = {}
    data = publish(
        cases, version, files, locked, full=action == "verify", atlas=atlas, pages=pages
    )
    if action in ("trace", "code"):
        entry = data["scenarios"][sid]
        emit(
            {
                "status": entry["status"],
                "data": entry["run"].get("spans" if action == "trace" else "calls", []),
            }
        )
        return int(entry["status"] in ("missing", "stale"))
    if action == "run":
        return int(data["scenarios"][sid]["status"] != "passed")
    if action == "serve":
        serve(change, atlas, pi, pages)
        return 0
    emit(dict(metrics=data["metrics"], errors=data["errors"]))
    return int(bool(data["errors"]))


def serve(change, atlas, pi, pages):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if pages is not None:
                if self.headers.get("Host") != address or self.path not in pages:
                    return self.send_error(404)
                body = pages[self.path]
            elif self.path == "/":
                body = (REPORT / "scenario-report.html").read_bytes()
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if (
                self.headers.get("Host") != address
                or self.headers.get("Origin") != "http://" + address
                or self.headers.get("X-Scenario") != "run"
            ):
                return self.send_error(403)
            match = re.fullmatch(r"/run/(SC-\d+)", urlparse(self.path).path)
            if not match:
                return self.send_error(404)
            try:
                execute("run", match[1], change, pi=pi, atlas=atlas, pages=pages)
            except Exception as exc:
                print(exc, file=sys.stderr)
                return self.send_error(500)
            self.send_response(204)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        address = f"127.0.0.1:{server.server_port}"
        print(f"http://{address}/", flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices="validate list get trace code generate regression run freeze ready review drift impact verify serve".split(),
    )
    parser.add_argument("id", nargs="?")
    parser.add_argument("--change")
    parser.add_argument("--bug")
    parser.add_argument(
        "--existing", action="append", default=[], metavar="SC-n=REASON"
    )
    parser.add_argument("--pi", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--atlas",
        type=Path,
        metavar="MODEL",
        help="Export the business map with verify, drift, run or serve",
    )
    parser.add_argument(
        "--atlas-project",
        action="append",
        default=[],
        metavar="NAME=DIR",
        help="Additional project with an existing scenario manifest",
    )
    parser.add_argument(
        "--atlas-source",
        type=Path,
        action="append",
        default=[],
        metavar="FILE",
        help="Opt in to Python excerpts from this file",
    )
    args = parser.parse_args()
    try:
        atlas = None
        if args.atlas or args.atlas_project or args.atlas_source:
            require(
                args.atlas and args.action in ("verify", "drift", "run", "serve"),
                "Укажите --atlas MODEL с verify, drift, run или serve",
            )
            atlas = dict(
                model=args.atlas, projects=args.atlas_project, sources=args.atlas_source
            )
        return execute(
            args.action, args.id, args.change, args.bug, args.existing, args.pi, atlas
        )
    except Exception as exc:
        print(f"Scenario Gate: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
