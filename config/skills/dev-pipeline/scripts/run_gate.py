#!/usr/bin/env python3
"""Run one gate command and append its real result to the dev-pipeline gate ledger.

Usage:
  python3 scripts/run_gate.py --task T --slice N --gate tests --actor worker \
      [--ledger .pi/gates.jsonl] [--passed N] [--failed N] [--skipped N] \
      [--coverage F] [--note TEXT] -- <command...>

The command inherits stdout/stderr; its real exit code becomes this script's exit code.
Exactly one JSON line is appended with the real UTC timestamp, the exact command, the real
exit code, and (when a repository is available) `head_sha` and `diff_sha256`, so the ledger
records what actually ran instead of what was claimed afterwards.
ponytail: this is discipline, not a sandbox — an agent can still hand-write ledger lines;
make fabrication pointless (cheapest correct path) rather than trying to prevent it.
"""

import argparse
import json
import shlex
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from check_gates import git_state  # one implementation of the repository identity

REQUIRED_FIELDS = ("ts", "task", "slice", "gate", "cmd", "exit", "actor")


def build_entry(args, exit_code, head_sha, diff_sha256):
    """Ledger line for one finished run; optional fields appear only when supplied."""
    entry = {
        "ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "task": args.task,
        "slice": args.slice,
        "gate": args.gate,
        "cmd": shlex.join(args.command),
        "exit": exit_code,
        "actor": args.actor,
    }
    for name in ("passed", "failed", "skipped", "coverage"):
        value = getattr(args, name)
        if value is not None:
            entry[name] = value
    if args.note:
        entry["note"] = args.note
    if head_sha is not None and diff_sha256 is not None:
        entry["head_sha"] = head_sha
        entry["diff_sha256"] = diff_sha256
    return entry


def run_and_log(args):
    missing = [name for name in ("task", "gate", "actor") if not getattr(args, name)]
    if missing:
        print("run_gate: missing " + ", ".join("--" + name for name in missing),
              file=sys.stderr)
        return 2
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    args.command = command
    if not command:
        print("run_gate: no command given; pass it after '--'", file=sys.stderr)
        return 2
    ledger = Path(args.ledger)
    ledger.parent.mkdir(parents=True, exist_ok=True)
    exit_code = subprocess.run(command, check=False).returncode
    state = git_state(ledger.parent)
    head_sha, diff_sha256 = state if state else (None, None)
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(build_entry(args, exit_code, head_sha, diff_sha256)) + "\n")
    return exit_code


def run_selftest():
    """Run a passing and a failing command against a temp ledger and check what was stored."""
    failures = []

    def expect(name, condition, detail):
        if not condition:
            failures.append(f"{name}: {detail}")

    with tempfile.TemporaryDirectory() as tmp:
        ledger = Path(tmp) / "nested" / "gates.jsonl"
        base = [
            sys.executable, str(Path(__file__).resolve()),
            "--task", "selftest", "--slice", "1", "--gate", "tests", "--actor", "worker",
            "--ledger", str(ledger), "--passed", "1", "--failed", "0",
        ]
        passing = subprocess.run(
            base + ["--", sys.executable, "-c", "print('ok')"], capture_output=True)
        failing = subprocess.run(
            base + ["--", sys.executable, "-c", "raise SystemExit(3)"], capture_output=True)
        expect("pass-exit", passing.returncode == 0, f"exit={passing.returncode}")
        expect("fail-exit", failing.returncode == 3, f"exit={failing.returncode}")
        expect("stdout-passthrough", b"ok" in passing.stdout, f"out={passing.stdout!r}")
        expect("ledger-created", ledger.is_file(), f"missing {ledger}")
        if ledger.is_file():
            entries = [json.loads(raw) for raw in ledger.read_text(encoding="utf-8").splitlines()
                       if raw.strip()]
            expect("two-lines", len(entries) == 2, f"n={len(entries)}")
            if len(entries) == 2:
                first, second = entries
                expect("real-exits", [first["exit"], second["exit"]] == [0, 3],
                       f"exits={[first['exit'], second['exit']]}")
                expect("required-fields", set(REQUIRED_FIELDS) <= set(first),
                       f"keys={sorted(first)}")
                expect("utc-ts", str(first["ts"]).endswith("Z"), f"ts={first['ts']}")
                expect("counters", first.get("passed") == 1, f"passed={first.get('passed')}")
                expect("cmd-recorded", "raise SystemExit(3)" in second["cmd"],
                       f"cmd={second['cmd']}")
    if failures:
        for failure in failures:
            print(f"SELFTEST FAIL {failure}")
        return 1
    print("SELFTEST OK")
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run a gate command and append its real result to the gate ledger.")
    parser.add_argument("--selftest", action="store_true",
                        help="verify the runner against a temp ledger and exit")
    parser.add_argument("--task", help="task identifier")
    parser.add_argument("--slice", type=int, default=0, help="slice number, 0 for task-global")
    parser.add_argument("--gate", help="stable gate name, e.g. tests")
    parser.add_argument("--actor", choices=("worker", "qa", "lead"))
    parser.add_argument("--ledger", default=".pi/gates.jsonl", help="gate ledger path")
    parser.add_argument("--passed", type=int, default=None)
    parser.add_argument("--failed", type=int, default=None)
    parser.add_argument("--skipped", type=int, default=None)
    parser.add_argument("--coverage", type=float, default=None)
    parser.add_argument("--note", default=None)
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="command to run, after '--'")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.selftest:
        return run_selftest()
    return run_and_log(args)


if __name__ == "__main__":
    sys.exit(main())
