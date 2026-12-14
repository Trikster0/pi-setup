#!/usr/bin/env python3
"""Machine-check the dev-pipeline append-only gate ledger `.pi/gates.jsonl`.

Subcommands:
  check (default)  verify ledger invariants; exit 0 iff every check passes
  retro            print review-findings, escape, and gate-activity tables
  --selftest       run built-in assertions on sample ledgers

Every check prints one `PASS|FAIL|WARN <check-name>: <detail>` line. Only `FAIL` lines
affect the exit code: `WARN` reports a diagnostic that needs judgement, not a gate.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ESCAPE_NOTE_RE = re.compile(r"introduced-by:\d+, should-have-been-caught-by:[A-Za-z0-9_-]+")
SPECIAL_GATES = ("scope", "escape")  # records, not gates whose failures must resolve
SEVERITIES = ("critical", "major", "minor", "nit")

# Sample ledgers used by --selftest (kept as raw JSONL strings, as stored on disk).

GOOD_LEDGER = (
    '{"ts":"2026-01-01T00:00:00Z","task":"t1","slice":0,"gate":"scope","cmd":"","exit":0,"actor":"worker","note":"applicable: ruff, tests, coverage"}\n'
    '{"ts":"2026-01-01T00:01:00Z","task":"t1","slice":1,"gate":"ruff","cmd":"ruff check .","exit":0,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:02:00Z","task":"t1","slice":1,"gate":"tests","cmd":"pytest -q","exit":0,"passed":12,"failed":0,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:03:00Z","task":"t1","slice":1,"gate":"coverage","cmd":"pytest --cov","exit":0,"coverage":95.0,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:04:00Z","task":"t1","slice":1,"gate":"tests","cmd":"pytest -q","exit":0,"passed":12,"actor":"lead"}\n'
)

RED_RUFF_LINE = (
    '{"ts":"2026-01-01T00:05:00Z","task":"t1","slice":1,"gate":"ruff",'
    '"cmd":"ruff check .","exit":1,"actor":"worker"}\n'
)
SLICE_MUTATION_LINE = (
    '{"ts":"2026-01-01T00:05:00Z","task":"t1","slice":1,"gate":"mutation",'
    '"cmd":"mutmut run","exit":0,"actor":"worker"}\n'
)
GLOBAL_MUTATION_LINE = (
    '{"ts":"2026-01-01T00:06:00Z","task":"t1","slice":0,"gate":"mutation",'
    '"cmd":"mutmut run","exit":0,"actor":"worker"}\n'
)
SMOKE_LINE = (
    '{"ts":"2026-01-01T00:07:00Z","task":"t1","slice":0,"gate":"smoke",'
    '"cmd":"python -m smoke","exit":0,"actor":"worker"}\n'
)
BAD_ESCAPE_LINE = (
    '{"ts":"2026-01-01T00:05:00Z","task":"t1","slice":1,"gate":"escape",'
    '"cmd":"","exit":1,"actor":"worker","note":"introduced-by:oops"}\n'
)

FULL_SCOPE_LEDGER = GOOD_LEDGER.replace(
    'applicable: ruff, tests, coverage', 'applicable: ruff, tests, coverage, mutation, smoke')
FULL_LEDGER = FULL_SCOPE_LEDGER + GLOBAL_MUTATION_LINE + SMOKE_LINE
NO_MUTATION_LEDGER = FULL_SCOPE_LEDGER + SMOKE_LINE

# Two tasks in one ledger: t2 has its own per-slice mutation but no task-global mutation
# or smoke. Only t2's own lines may satisfy t2.
CROSS_TASK_LEDGER = (
    '{"ts":"2026-01-01T00:00:00Z","task":"t1","slice":0,"gate":"scope","cmd":"","exit":0,"actor":"worker","note":"applicable: tests"}\n'
    '{"ts":"2026-01-01T00:01:00Z","task":"t1","slice":1,"gate":"tests","cmd":"pytest -q","exit":0,"passed":3,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:02:00Z","task":"t1","slice":1,"gate":"mutation","cmd":"mutmut run","exit":0,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:03:00Z","task":"t1","slice":0,"gate":"mutation","cmd":"mutmut run","exit":0,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:04:00Z","task":"t1","slice":0,"gate":"smoke","cmd":"python -m smoke","exit":0,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:05:00Z","task":"t1","slice":1,"gate":"tests","cmd":"pytest -q","exit":0,"passed":3,"actor":"lead"}\n'
    '{"ts":"2026-01-01T00:06:00Z","task":"t2","slice":0,"gate":"scope","cmd":"","exit":0,"actor":"worker","note":"applicable: tests, mutation, smoke"}\n'
    '{"ts":"2026-01-01T00:07:00Z","task":"t2","slice":1,"gate":"tests","cmd":"pytest -q","exit":0,"passed":2,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:08:00Z","task":"t2","slice":1,"gate":"mutation","cmd":"mutmut run","exit":0,"actor":"worker"}\n'
    '{"ts":"2026-01-01T00:09:00Z","task":"t2","slice":1,"gate":"tests","cmd":"pytest -q","exit":0,"passed":2,"actor":"lead"}\n'
)

BELOW_FLOOR_LEDGER = GOOD_LEDGER.replace('"coverage":95.0', '"coverage":42.0')
NO_SLICE_COVERAGE_LEDGER = "\n".join(
    line for line in GOOD_LEDGER.splitlines() if '"gate":"coverage"' not in line) + "\n"
LEAD_WRONG_GATE_LEDGER = GOOD_LEDGER.replace(
    '"gate":"tests","cmd":"pytest -q","exit":0,"passed":12,"actor":"lead"',
    '"gate":"ruff","cmd":"ruff check .","exit":0,"actor":"lead"')


def with_identity(text, head_sha, diff_sha256):
    """Ledger text with head_sha/diff_sha256 stamped on every line (source-identity tests)."""
    rows, errors = parse_ledger(text)
    if errors:
        raise ValueError(f"Invalid selftest ledger: {errors}")
    return "".join(
        json.dumps(dict(row, head_sha=head_sha, diff_sha256=diff_sha256)) + "\n"
        for row in rows
    )


def parse_ledger(text):
    """Split JSONL text into (valid dict lines, [(lineno, error message)])."""
    lines = []
    errors = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        raw = raw.strip()
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError as exc:
            errors.append((lineno, str(exc)))
            continue
        if not isinstance(obj, dict):
            errors.append((lineno, "not a JSON object"))
            continue
        lines.append(obj)
    return lines, errors


def parse_applicable(note):
    """Gate names after 'applicable:' in a scope note, or None if absent/empty."""
    if not note or "applicable:" not in note:
        return None
    names = [part.strip() for part in note.split("applicable:", 1)[1].split(",")]
    names = [name for name in names if name]
    return names or None


def latest(lines):
    # ISO-8601 timestamps sort lexically; on ties the last appended record wins.
    return max(reversed(lines), key=lambda line: str(line.get("ts", "")))


def slice_of(line):
    return int(line.get("slice") or 0)


def by_task(lines):
    grouped = {}
    for line in lines:
        grouped.setdefault(line.get("task"), []).append(line)
    return grouped


def result_line(name, problems, ok_detail):
    if problems:
        return f"FAIL {name}: " + "; ".join(problems)
    return f"PASS {name}: {ok_detail}"


def warn_line(name, problems, ok_detail):
    if problems:
        return f"WARN {name}: " + "; ".join(problems)
    return f"PASS {name}: {ok_detail}"


def git_state(repo_dir):
    """Return (HEAD sha, sha256 of `git diff HEAD`) for repo_dir, or None if unavailable.

    `git -C repo_dir` is used because the checker runs from the skill directory while the
    ledger lives in the project repository.
    ponytail: `git diff HEAD` ignores untracked files, so a brand-new file is not part of
    diff_sha256; hash `git status --porcelain` too if that gap ever matters.
    """

    def run(*args):
        return subprocess.run(
            ["git", "-C", str(repo_dir), *args], capture_output=True, check=False)

    try:
        head = run("rev-parse", "HEAD")
        diff = run("diff", "HEAD")
    except OSError:
        return None
    if head.returncode != 0 or diff.returncode != 0:
        return None
    return head.stdout.decode("utf-8", "replace").strip(), hashlib.sha256(diff.stdout).hexdigest()


def binding_targets(tasks, applicable):
    """(line, label) pairs whose source identity must match the current repository state."""
    targets = []
    for task, names in applicable.items():
        task_lines = tasks[task]
        for gate in names:
            gate_lines = [line for line in task_lines if line.get("gate") == gate]
            if gate_lines:
                targets.append((latest(gate_lines), f"{task}/{gate}"))
    return targets


def run_checks(text, mode, coverage_min, task_filter=None, current_head=None,
               current_diff=None):
    """Run ledger checks on JSONL text; return (exit code, printed output lines).

    current_head/current_diff are the current repository identity. They default to None so
    --selftest and offline runs skip source-identity binding instead of depending on a repo.
    """
    out = []
    lines, errors = parse_ledger(text)
    if errors:
        out.extend(f"FAIL parse: line {lineno}: {msg}" for lineno, msg in errors)
    elif not lines and mode == "quick":
        return 0, ["PASS parse: empty ledger; no declared quick gates"]
    elif not lines:
        out.append("FAIL parse: no ledger lines found")
    else:
        out.append(f"PASS parse: {len(lines)} line(s)")
    if task_filter is not None:
        lines = [line for line in lines if line.get("task") == task_filter]
        if not lines:
            if mode == "quick" and not errors:
                out.append(f"PASS scope: no declared gates for quick task '{task_filter}'")
                return 0, out
            out.append(f"FAIL parse: no lines for task '{task_filter}'")
            return 1, out
    if not lines:
        return 1, out

    # Coverage is diagnostic only, including its exit and source identity. Mutation
    # evidence is task-global: per-slice history cannot satisfy or block that gate.
    tasks = {
        task: [line for line in rows if line.get("gate") != "coverage"
               and (line.get("gate") != "mutation" or slice_of(line) == 0)]
        for task, rows in by_task(lines).items()
    }

    # 1) scope: exactly one scope line per task, note declaring applicable gates
    scope_problems = []
    applicable = {}
    for task, task_lines in tasks.items():
        scopes = [line for line in task_lines if line.get("gate") == "scope"]
        if len(scopes) != 1:
            scope_problems.append(f"{task}: {len(scopes)} scope line(s), need exactly 1")
            continue
        names = parse_applicable(scopes[0].get("note"))
        if names is None:
            scope_problems.append(f"{task}: scope note lacks an 'applicable:' gate list")
            continue
        applicable[task] = [name for name in names if name != "coverage"]
    out.append(result_line("scope", scope_problems, f"{len(tasks)} task(s) checked"))
    if mode in ("standard", "full"):
        for task, names in applicable.items():
            if not names:
                out.append(f"WARN empty-gates: {task}: no required gates declared")

    # 2) declared-gates-green: every declared gate logged, latest line exit 0
    problems = []
    for task, names in applicable.items():
        task_lines = tasks[task]
        for gate in names:
            gate_lines = [line for line in task_lines if line.get("gate") == gate]
            if not gate_lines:
                problems.append(f"{task}: declared gate '{gate}' never logged")
                continue
            last = latest(gate_lines)
            if last.get("exit") != 0:
                problems.append(
                    f"{task}/{gate}: latest exit {last.get('exit')} at ts={last.get('ts')}"
                )
    out.append(result_line("declared-gates-green", problems, "all declared gates green"))

    # 3) no-unresolved-failures: latest line of every (task, gate) pair is green
    problems = []
    for task, task_lines in tasks.items():
        groups = {}
        for line in task_lines:
            gate = line.get("gate")
            if not isinstance(gate, str) or gate in SPECIAL_GATES:
                continue
            if gate in ("mutation", "smoke") and gate not in applicable.get(task, []):
                continue
            groups.setdefault(gate, []).append(line)
        for gate, gate_lines in sorted(groups.items()):
            last = latest(gate_lines)
            if last.get("exit") != 0:
                problems.append(
                    f"{task}/{gate}: latest exit {last.get('exit')} at ts={last.get('ts')}"
                )
    out.append(result_line(
        "no-unresolved-failures", problems, "latest line green for every (task, gate)"))

    # 4) lead-lines: every slice needs a lead line that actually re-verified a gate that is
    #    applicable to the task; when tests are applicable the lead must rerun the tests.
    problems = []
    for task, task_lines in tasks.items():
        names = applicable.get(task, [])
        if not names:
            continue
        required = "tests" if "tests" in names else None
        slices = sorted({slice_of(line) for line in task_lines
                         if slice_of(line) > 0
                         and (line.get("gate") not in ("mutation", "smoke")
                              or line.get("gate") in names)})
        for slice_no in slices:
            lead_lines = [
                line for line in task_lines
                if slice_of(line) == slice_no and line.get("actor") == "lead"
                and line.get("exit") == 0
            ]
            if required is not None:
                eligible = [line for line in lead_lines if line.get("gate") == required]
            else:
                eligible = [line for line in lead_lines if line.get("gate") in names]
            if not eligible:
                wanted = (f"gate '{required}'" if required is not None
                          else "an applicable gate")
                problems.append(
                    f"{task}: slice {slice_no} has no passing lead line for {wanted}")
    out.append(result_line(
        "lead-lines", problems, "every slice has a passing lead line on an applicable gate"))

    # 5) escape-format: escape notes name the introducing slice and missed gate
    problems = []
    escape_count = 0
    for line in lines:
        if line.get("gate") != "escape":
            continue
        escape_count += 1
        note = (line.get("note") or "").strip()
        if not ESCAPE_NOTE_RE.fullmatch(note):
            problems.append(
                f"{line.get('task')} slice {line.get('slice')}: bad note {note!r}")
    out.append(result_line(
        "escape-format", problems, f"{escape_count} escape line(s) well-formed"))

    # 6) source-identity: the reviewed diff must still be the current HEAD/diff. Stale
    #    identity blocks Full Mode and is a diagnostic in Standard Mode; unbound lines are a
    #    transitional warning so older ledgers keep working.
    if current_head is None or current_diff is None:
        out.append("PASS source-identity: skipped (no repository context supplied)")
    else:
        stale = []
        unbound = []
        for line, label in binding_targets(tasks, applicable):
            head_sha = line.get("head_sha")
            diff_sha = line.get("diff_sha256")
            if not head_sha and not diff_sha:
                unbound.append(label)
                continue
            mismatched = [
                name for name, recorded, current in (
                    ("head_sha", head_sha, current_head),
                    ("diff_sha256", diff_sha, current_diff),
                ) if recorded and recorded != current
            ]
            if mismatched:
                stale.append(f"{label}: stale " + ", ".join(mismatched))
        prefix = "FAIL" if mode == "full" else "WARN"
        if stale:
            out.append(f"{prefix} source-identity: " + "; ".join(stale))
        else:
            out.append("PASS source-identity: reviewed lines match current HEAD and diff")
        out.append(warn_line(
            "source-identity-unbound", unbound,
            "every bound line carries head_sha and diff_sha256"))

    code = 0 if not any(line.startswith("FAIL") for line in out) else 1
    return code, out


def cmd_check(args):
    try:
        text = Path(args.ledger).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        if args.mode == "quick":
            print("Quick mode: no gate ledger and no declared gates.")
            return 0
        print(f"FAIL parse: cannot read {args.ledger}: {exc}")
        return 1
    except OSError as exc:
        print(f"FAIL parse: cannot read {args.ledger}: {exc}")
        return 1
    # The ledger lives in the project repository; the checker may run from the skill dir.
    state = git_state(Path(args.ledger).parent)
    if state is None:
        print("WARN source-identity: git or repository unavailable; binding checks skipped")
        current_head = current_diff = None
    else:
        current_head, current_diff = state
    code, out = run_checks(
        text, args.mode, args.coverage_min, args.task, current_head, current_diff)
    for line in out:
        print(line)
    return code


def parse_report_name(report_path):
    """(task, reviewer) from a `<task>-<slice>-<reviewer>` stem, else (None, stem)."""
    match = re.match(r"^(.+)-(\d+)-(.+)$", report_path.stem)
    if not match:
        return None, report_path.stem
    return match.group(1), match.group(3)


def review_source(report, report_path):
    """Reviewer from the report fields, else from <task>-<slice>-<reviewer> filename."""
    for key in ("reviewer", "gate"):
        value = report.get(key)
        if value:
            return str(value)
    return parse_report_name(report_path)[1]


def report_entries(report, report_path, notes):
    """(task, [(reviewer, severity)]) for one report: contract object, or legacy array."""
    task = parse_report_name(report_path)[0]
    if isinstance(report, dict) and isinstance(report.get("findings"), list):
        reviewer = review_source(report, report_path)
        entries = report["findings"]
    elif isinstance(report, list):
        reviewer = None
        entries = report
    elif isinstance(report, dict):
        reviewer = None
        entries = [report]
    else:
        notes.append(f"Note: skipped {report_path.name} (not a JSON object).")
        return task, []
    rows = []
    for finding in entries:
        if not isinstance(finding, dict):
            notes.append(f"Note: skipped entry in {report_path.name} (not a JSON object).")
            continue
        rows.append((reviewer or review_source(finding, report_path),
                     str(finding.get("severity", "unknown"))))
    return task, rows


def print_table(headers, rows):
    """Aligned plain-text table: header line then one line per row."""
    cells = [[str(cell) for cell in row] for row in rows]
    header = [str(cell) for cell in headers]
    widths = [max(len(row[i]) for row in cells + [header]) for i in range(len(header))]

    def line(row):
        return "  ".join(value.ljust(width) for value, width in zip(row, widths, strict=True))

    print(line(header))
    for row in cells:
        print(line(row))


def cmd_retro(args):
    notes = []
    lines = []
    try:
        text = Path(args.ledger).read_text(encoding="utf-8")
    except OSError as exc:
        notes.append(f"Note: ledger {args.ledger} unreadable ({exc}); empty ledger tables.")
    else:
        lines, errors = parse_ledger(text)
        if errors:
            notes.append(
                f"Note: skipped {len(errors)} malformed ledger line(s), "
                f"first at line {errors[0][0]}.")

    # Task recency is the newest ts of its lines; --window keeps only the last N tasks.
    window_tasks = None
    if lines:
        newest = {}
        for line in lines:
            task = line.get("task")
            ts = str(line.get("ts", ""))
            if ts > newest.get(task, ""):
                newest[task] = ts
        ordered = sorted(newest, key=lambda task: (newest[task], str(task)), reverse=True)
        window_tasks = set(ordered[:args.window])
        lines = [line for line in lines if line.get("task") in window_tasks]
        print(f"Retro window: {len(window_tasks)} task(s) by ledger ts: "
              + ", ".join(str(task) for task in ordered[:args.window]))
    else:
        print(f"Retro window: {args.window} (no ledger tasks; showing everything)")

    findings = []
    reviews_dir = Path(args.reviews)
    if not reviews_dir.is_dir():
        notes.append(f"Note: reviews directory {args.reviews} not found.")
    else:
        report_files = sorted(reviews_dir.glob("*.json"))
        if not report_files:
            notes.append(f"Note: no *.json review reports in {args.reviews}.")
        for report_path in report_files:
            try:
                report = json.loads(report_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                notes.append(f"Note: skipped {report_path.name} ({exc}).")
                continue
            report_task, rows = report_entries(report, report_path, notes)
            if window_tasks is not None:
                if report_task is None:
                    notes.append(
                        f"Note: {report_path.name} has no parseable task prefix; "
                        "counted outside the window.")
                elif report_task not in window_tasks:
                    continue
            findings.extend(rows)

    for note in notes:
        print(note)

    print("Findings by source")
    if findings:
        counts = {}
        for source, severity in findings:
            row = counts.get(source)
            if row is None:
                row = counts[source] = dict.fromkeys((*SEVERITIES, "total"), 0)
            row["total"] += 1
            if severity in SEVERITIES:
                row[severity] += 1
        rows = [
            [source] + [counts[source][name] for name in SEVERITIES] + [counts[source]["total"]]
            for source in sorted(counts)
        ]
        print_table(["source", *SEVERITIES, "total"], rows)
    else:
        print("No review findings.")

    print("Escapes")
    escapes = [line for line in lines if line.get("gate") == "escape"]
    if escapes:
        print_table(
            ["task", "slice", "ts", "note"],
            [[line.get("task"), line.get("slice"), line.get("ts"), line.get("note") or ""]
             for line in escapes])
    else:
        print("No escapes recorded.")

    print("Gate activity")
    runs = {}
    for line in lines:
        gate = line.get("gate")
        if not isinstance(gate, str):
            continue
        ran, failed = runs.get(gate, (0, 0))
        runs[gate] = (ran + 1, failed + (0 if line.get("exit") == 0 else 1))
    if runs:
        rows = [
            [gate, ran, failed]
            for gate, (ran, failed) in sorted(runs.items(), key=lambda item: (-item[1][0], item[0]))
        ]
        print_table(["gate", "runs", "failed-runs"], rows)
    else:
        print("No gate activity.")
    return 0


def run_selftest():
    """Built-in assertions on sample ledgers; the script's own runnable check."""
    failures = []

    def expect(name, condition, detail):
        if not condition:
            failures.append(f"{name}: {detail}")

    # 1) good standard ledger passes
    code, out = run_checks(GOOD_LEDGER, "standard", 90.0)
    expect("good-standard", code == 0, f"exit={code} out={out}")

    # 2) latest ruff line exit 1 -> exit 1 with a declared/unresolved FAIL
    code, out = run_checks(GOOD_LEDGER + RED_RUFF_LINE, "standard", 90.0)
    expect("ruff-red-exit", code == 1, f"exit={code}")
    expect(
        "ruff-red-fail-line",
        any(line.startswith(("FAIL no-unresolved-failures", "FAIL declared-gates-green"))
            for line in out),
        f"out={out}")

    # 3) Declared mutation needs a passing task-global result, never a per-slice run.
    code, out = run_checks(FULL_LEDGER, "full", 90.0)
    expect("full-global-only", code == 0, f"exit={code} out={out}")
    code, out = run_checks(FULL_SCOPE_LEDGER + SLICE_MUTATION_LINE + SMOKE_LINE, "full", 90.0)
    expect("full-slice-only", code == 1 and any("mutation" in s for s in out), str(out))
    red_global = GLOBAL_MUTATION_LINE.replace('"exit":0', '"exit":1')
    later_slice = SLICE_MUTATION_LINE.replace("00:05:00", "00:07:00")
    code, out = run_checks(FULL_SCOPE_LEDGER + red_global + SMOKE_LINE + later_slice, "full", 90.0)
    expect("full-red-global", code == 1 and any("mutation" in s for s in out), str(out))

    # 4) Missing declared mutation fails, but Full alone does not declare it.
    code, out = run_checks(NO_MUTATION_LEDGER, "full", 90.0)
    expect("full-no-mutation", code == 1 and any("mutation" in s for s in out), str(out))
    code, out = run_checks(GOOD_LEDGER, "full", 90.0)
    expect("full-optional-mutation", code == 0, f"exit={code} out={out}")

    # 5) malformed escape note fails
    code, out = run_checks(GOOD_LEDGER + BAD_ESCAPE_LINE, "standard", 90.0)
    expect(
        "bad-escape",
        code == 1 and any(line.startswith("FAIL escape-format") for line in out),
        f"exit={code} out={out}")

    # 6) Another task's global mutation/smoke must not satisfy a declared gate.
    code, out = run_checks(CROSS_TASK_LEDGER, "full", 90.0)
    expect("cross-task-isolation", code == 1 and any("t2" in line for line in out), str(out))

    # 7–8) Coverage has no threshold and a missing measurement never blocks.
    code, out = run_checks(BELOW_FLOOR_LEDGER, "standard", 90.0)
    expect("coverage-no-floor", code == 0 and not any("coverage-floor" in s for s in out), str(out))
    code, out = run_checks(NO_SLICE_COVERAGE_LEDGER, "standard", 90.0)
    expect("coverage-slice-optional", code == 0, f"exit={code} out={out}")

    # 9) source-identity: matching values pass; stale blocks full and warns in standard
    bound = with_identity(FULL_LEDGER, "a" * 40, "b" * 64)
    code, out = run_checks(bound, "full", 90.0, None, "a" * 40, "b" * 64)
    expect("binding-match", code == 0, f"exit={code} out={out}")
    legacy = with_identity(SLICE_MUTATION_LINE, "c" * 40, "d" * 64)
    code, out = run_checks(bound + legacy, "full", 90.0, None, "a" * 40, "b" * 64)
    expect("binding-ignores-legacy-slice-mutation", code == 0, f"exit={code} out={out}")
    code, out = run_checks(bound, "full", 90.0, None, "c" * 40, "b" * 64)
    expect(
        "binding-stale-full",
        code == 1 and any(line.startswith("FAIL source-identity") for line in out),
        f"exit={code} out={out}")
    code, out = run_checks(bound, "standard", 90.0, None, "c" * 40, "b" * 64)
    expect(
        "binding-stale-standard",
        code == 0 and any(line.startswith("WARN source-identity") for line in out),
        f"exit={code} out={out}")

    # 10) unbound lines warn instead of failing (transitional backward compatibility)
    code, out = run_checks(GOOD_LEDGER, "standard", 90.0, None, "a" * 40, "b" * 64)
    expect(
        "binding-unbound-warn",
        code == 0 and any(line.startswith("WARN source-identity-unbound") for line in out),
        f"exit={code} out={out}")

    # 11) a lead line that re-ran a non-tests gate does not satisfy the tests declaration
    code, out = run_checks(LEAD_WRONG_GATE_LEDGER, "standard", 90.0)
    expect(
        "lead-wrong-gate",
        code == 1 and any(line.startswith("FAIL lead-lines") for line in out),
        f"exit={code} out={out}")

    # 12) retro: contract-object reports count their findings, window keeps recent tasks
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        ledger_path = tmp_path / "gates.jsonl"
        ledger_path.write_text(
            '{"ts":"2026-01-01T00:00:00Z","task":"t-old","slice":0,"gate":"scope",'
            '"cmd":"","exit":0,"actor":"worker","note":"applicable: tests"}\n'
            + GOOD_LEDGER, encoding="utf-8")
        reviews = tmp_path / "reviews"
        reviews.mkdir()
        (reviews / "t1-1-review-tests.json").write_text(json.dumps({
            "reviewer": "review-tests",
            "base_commit": "a" * 40,
            "diff_sha256": "b" * 64,
            "findings": [
                {"severity": "major", "file": "src/a.py:1", "issue": "x", "suggestion": "y"},
                {"severity": "nit", "file": "src/a.py:2", "issue": "x", "suggestion": "y"},
            ],
            "verdict": "request_changes",
        }), encoding="utf-8")
        (reviews / "t-old-1-review-arch.json").write_text(json.dumps({
            "reviewer": "review-arch",
            "findings": [{"severity": "major", "file": "src/b.py:1"}],
            "verdict": "request_changes",
        }), encoding="utf-8")
        buffer = StringIO()
        with redirect_stdout(buffer):
            cmd_retro(parse_args([
                "retro", str(ledger_path), "--reviews", str(reviews), "--window", "1"]))
        retro_out = buffer.getvalue()
    expect(
        "retro-contract-object",
        any(row.split() == ["review-tests", "0", "1", "0", "1", "2"]
            for row in retro_out.splitlines()),
        f"out={retro_out}")
    expect(
        "retro-window",
        "review-arch" not in retro_out and "review-tests" in retro_out,
        f"out={retro_out}")

    if failures:
        for failure in failures:
            print(f"SELFTEST FAIL {failure}")
        return 1
    print("SELFTEST OK")
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Check the dev-pipeline gate ledger or print a retro report.")
    parser.add_argument(
        "--selftest", action="store_true",
        help="run built-in sample-ledger assertions and exit")
    parser.add_argument(
        "command", nargs="?", default="check",
        help="'check' (default) or 'retro'; a bare path is treated as the ledger for check")
    parser.add_argument("ledger", nargs="?", default=".pi/gates.jsonl", help="gate ledger path")
    parser.add_argument("--mode", choices=("quick", "standard", "full"), default="standard")
    # Kept for existing callers; no coverage threshold is applied.
    parser.add_argument("--coverage-min", type=float, default=None,
                        help="deprecated and ignored; coverage never blocks acceptance")
    parser.add_argument("--task", default=None, help="restrict checks to one task")
    parser.add_argument("--reviews", default=".pi/reviews", help="retro: review report directory")
    parser.add_argument(
        "--window", type=int, default=5,
        help="retro: include only the N most recently active ledger tasks")
    args = parser.parse_args(argv)
    if args.command not in ("check", "retro"):
        args.ledger = args.command
        args.command = "check"
    return args


def main(argv=None):
    args = parse_args(argv)
    if args.selftest:
        return run_selftest()
    if args.command == "retro":
        return cmd_retro(args)
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
