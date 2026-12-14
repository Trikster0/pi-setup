#!/usr/bin/env python3
"""Merge an accepted change delta into the current truth (references/spec-format.md).

Usage:
  python3 scripts/spec_merge.py --change add-invoices [--root .] [--dry-run] [--selftest]

`spec/changes/<change>/<capability>.md` is applied to `spec/<capability>.md`:
ADDED appends, MODIFIED replaces the block, REMOVED deletes it. The whole merge is built
in memory and only written when every block applies cleanly — a conflict leaves the spec
tree exactly as it was. `--dry-run` prints the result instead of writing.

ponytail: the delta is merged textually, not semantically. Ceiling: two changes touching
the same UC must be applied one after another — the second one sees the merged base, its
`База` binding no longer matches, and both scripts refuse it. No three-way merge, and none
is needed while one change is active at a time.
"""

import argparse
import sys
from pathlib import Path

from spec_check import (
    BASE_FIELD,
    DECISION_HEADER,
    NO_DECISIONS,
    base_hash,
    check_base_binding,
    parse_base,
    parse_delta,
    parse_typed,
    read,
    render_block,
)

JOURNAL = "# Журнал решений"


def merge_capability(base_text, blocks):
    """Return (merged_text, problems); a conflict means no text at all."""
    problems = []
    sections = parse_base(base_text)
    order = list(sections)

    def replace(uc_id, title, body):
        sections[uc_id] = (title, body)

    for block in blocks:
        where = f"{block['file']}:{block['line']}"
        uc_id, op = block["id"], block["op"]
        if op == "ADDED":
            if uc_id in sections:
                problems.append(f"{where}: ADDED {uc_id} уже есть в спеке — замени на MODIFIED")
                continue
            replace(uc_id, block["title"],
                    [f"## {uc_id} {block['title']}".rstrip()] + render_block(block).splitlines())
            order.append(uc_id)
        elif op == "MODIFIED":
            if uc_id not in sections:
                problems.append(f"{where}: MODIFIED {uc_id}, но в спеке его нет — замени на ADDED")
                continue
            problem = check_base_binding(block, sections, where, Path(block["file"]).stem)
            if problem:
                problems.append(problem)
                continue
            replace(uc_id, block["title"],
                    [f"## {uc_id} {block['title']}".rstrip()] + render_block(block).splitlines())
        elif op == "REMOVED":
            if uc_id not in sections:
                problems.append(f"{where}: REMOVED {uc_id}, но в спеке его нет — убери блок")
                continue
            del sections[uc_id]
            order.remove(uc_id)
    if problems:
        return None, problems
    body = "\n\n".join("\n".join(sections[uc_id][1]).strip()
                       for uc_id in sorted(order, key=lambda value: int(value.split("-")[1])))
    return body.strip() + "\n", []


def merge_decisions(existing_text, blocks, change):
    """Append the change's decisions to `spec/decisions.md`; an id already there is kept once."""
    if not blocks:
        return None
    known = {block["id"] for block in parse_typed(existing_text, DECISION_HEADER)}
    text = (existing_text.rstrip() + "\n") if existing_text.strip() else JOURNAL + "\n"
    added = 0
    for block in blocks:
        if block["id"] in known:
            continue
        added += 1
        lines = ["", f"## {block['id']} {block['title']}".rstrip()]
        for name, value in block["fields"].items():
            lines.append(f"- **{name}**: {value}")
        if not block["fields"].get("Источник"):
            lines.append(f"- **Источник**: change `{change}`")
        text += "\n".join(lines) + "\n"
    return text if added else None


def run(change, root=None, dry_run=False):
    root = Path(root or ".").resolve()
    change_dir = root / "spec" / "changes" / change
    if not change_dir.is_dir():
        print(f"spec_merge: нет каталога {change_dir}")
        return 1
    planned, problems = [], []
    for path in sorted(change_dir.glob("*.md")):
        if path.name in ("intent.md", "decisions.md"):
            continue
        blocks, parse_problems = parse_delta(read(path), path)
        problems.extend(parse_problems)
        target = root / "spec" / path.name
        merged, conflicts = merge_capability(read(target) if target.is_file() else "", blocks)
        problems.extend(conflicts)
        if merged is not None:
            planned.append((target, merged))
    if problems:
        for problem in problems:
            print(problem)
        print(f"spec_merge: изменение {change} не слито, spec/ не тронут")
        return 1
    decisions_path = change_dir / "decisions.md"
    journal_path = root / "spec" / "decisions.md"
    if decisions_path.is_file():
        journal = read(journal_path) if journal_path.is_file() else ""
        blocks = parse_typed(read(decisions_path), DECISION_HEADER)
        merged_journal = merge_decisions(journal, blocks, change)
        if merged_journal is not None:
            planned.append((journal_path, merged_journal))
        elif not blocks and NO_DECISIONS not in read(decisions_path):
            problems.append(f"{decisions_path}: нет ни одной записи и нет строки «- {NO_DECISIONS}»")
    if problems:
        for problem in problems:
            print(problem)
        print(f"spec_merge: изменение {change} не слито, spec/ не тронут")
        return 1
    for target, merged in planned:
        if dry_run:
            print(f"# {target}")
            print(merged)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(merged, encoding="utf-8")
            print(f"spec_merge: {target.relative_to(root)} обновлён ({change})")
    if not dry_run:
        print(f"spec_merge: каталог spec/changes/{change} не удалён — удали его сам, если слияние принято")
    return 0


def run_selftest():
    import tempfile

    failures = []

    def expect(name, condition):
        if not condition:
            failures.append(name)

    base = "## UC-1 Первый\n- **Критичность**: minor\n\n## UC-2 Второй\n- **Критичность**: minor\n"
    binding = f"- **{BASE_FIELD}**: {base_hash(parse_base(base)['UC-2'])}\n"
    delta = (
        "## ADDED UC-3 Третий\n- **Критичность**: major\n- **Актор**: a\n- **Цель**: b\n"
        "- **Гарантия успеха**: c\n- **Минимальная гарантия**: d\n### Сценарии\n"
        "- UC-3.S1 условие → исход; не тестируется: нет внешнего сервиса\n\n"
        "## MODIFIED UC-2 Второй новый\n" + binding +
        "- **Критичность**: major\n- **Актор**: a\n"
        "- **Цель**: b\n- **Гарантия успеха**: c\n- **Минимальная гарантия**: d\n"
        "### Сценарии\n- UC-2.S1 условие → исход\n\n"
        "## REMOVED UC-1\n- **Причина**: устарел\n"
    )
    blocks, _ = parse_delta(delta, Path("billing.md"))
    merged, problems = merge_capability(base, blocks)
    expect("no-conflict", not problems)
    merged = merged or ""
    expect("added", "## UC-3 Третий" in merged)
    expect("modified", "## UC-2 Второй новый" in merged)
    expect("removed", "UC-1" not in merged)
    expect("sorted", merged.index("UC-2") < merged.index("UC-3"))

    stale, problems = merge_capability(base, parse_delta("## MODIFIED UC-9 Нет\n", Path("x.md"))[0])
    expect("stale-modified-refused", stale is None and problems)

    unbound, problems = merge_capability(
        base, parse_delta(delta.replace(binding, ""), Path("billing.md"))[0])
    expect("unbound-modified-refused", unbound is None and problems)

    stale_binding, problems = merge_capability(
        base, parse_delta(delta.replace(binding, f"- **{BASE_FIELD}**: 000000000000\n"),
                          Path("billing.md"))[0])
    expect("stale-base-binding-refused", stale_binding is None and problems)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "spec").mkdir()
        (root / "spec" / "billing.md").write_text(base, encoding="utf-8")
        change = root / "spec" / "changes" / "c1"
        change.mkdir(parents=True)
        (change / "billing.md").write_text(
            delta.replace("### Сценарии", "- не тестируется: нет сервиса\n### Сценарии", 1),
            encoding="utf-8")
        expect("legacy-waiver-refused-without-writes", run("c1", root) == 1
               and read(root / "spec" / "billing.md") == base)
        (change / "billing.md").write_text(delta, encoding="utf-8")
        (change / "decisions.md").write_text(
            "## D-1 Числовая колонка\n- **Вопрос**: смесь чисел и текста?\n"
            "- **Ответ**: отказ с номером строки.\n", encoding="utf-8")
        expect("dry-run-writes-nothing", run("c1", root, dry_run=True) == 0
               and read(root / "spec" / "billing.md") == base)
        expect("merge-writes", run("c1", root) == 0
               and "- UC-3.S1 условие → исход; не тестируется: нет внешнего сервиса"
               in read(root / "spec" / "billing.md"))
        expect("binding-not-in-base", BASE_FIELD not in read(root / "spec" / "billing.md"))
        journal = read(root / "spec" / "decisions.md")
        expect("journal-appended", "## D-1 Числовая колонка" in journal
               and "change `c1`" in journal)
        once = merge_decisions(journal, parse_typed(read(change / "decisions.md"), DECISION_HEADER), "c1")
        expect("journal-idempotent", once is None)
    for failure in failures:
        print(f"SELFTEST FAIL {failure}")
    if failures:
        return 1
    print("SELFTEST OK")
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Merge an accepted change into the spec.")
    parser.add_argument("--change", help="change identifier, spec/changes/<change>/")
    parser.add_argument("--root", default=".", help="project root")
    parser.add_argument("--dry-run", action="store_true", help="print instead of writing")
    parser.add_argument("--selftest", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.selftest:
        return run_selftest()
    if not args.change:
        print("spec_merge: нужен --change <id>", file=sys.stderr)
        return 2
    return run(args.change, args.root, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
