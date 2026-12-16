#!/usr/bin/env python3
"""Structural check of the declarative spec of one change (references/spec-format.md).

Usage:
  python3 scripts/spec_check.py --change add-invoices [--root .] [--effective]
                                [--allow-open-questions] [--selftest]

Reads `spec/changes/<change>/{intent.md,<capability>.md}` and the current truth in
`spec/<capability>.md`. Every problem is printed as `<file>:<line>: <what is wrong and
what to do>` and the exit code is 1; an empty spec tree is one problem, not a crash.

ponytail: one flat pass over markdown, no parser library. Ceiling: the block grammar is
a handful of `##`/`###` headers and `Поле: значение` lines — if the format ever grows
nested structures, replace the line scanner with a real markdown AST walk.
"""

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

OPERATIONS = ("ADDED", "MODIFIED", "REMOVED")
PRIORITIES = ("critical", "major", "minor")
TRACEABLE = ("critical", "major")
OPEN_QUESTION = "[НУЖНО УТОЧНЕНИЕ]"
# `MODIFIED` names the base block it was written against; the field stays in the delta and
# never reaches the current truth.
BASE_FIELD = "База"
# Required fields per operation; REMOVED only has to say why it goes away.
REQUIRED_FIELDS = {
    "ADDED": ("Критичность", "Актор", "Цель", "Гарантия успеха", "Минимальная гарантия"),
    "MODIFIED": ("Критичность", "Актор", "Цель", "Гарантия успеха", "Минимальная гарантия"),
    "REMOVED": ("Причина",),
}

UC_HEADER = re.compile(r"^##\s+(ADDED|MODIFIED|REMOVED)\s+(UC-\d+)\b\s*(.*)$")
BASE_HEADER = re.compile(r"^##\s+(UC-\d+)\b\s*(.*)$")
SCENARIO = re.compile(r"^\s*-\s+(UC-\d+)\.S(\d+)\s+(.*)$")
FIELD = re.compile(r"^\s*[-*]?\s*\*{0,2}([^:*]+?)\*{0,2}\s*:\s*(.*)$")
UNTESTED = "; не тестируется:"
RULES_HEADER = re.compile(r"^##\s+(R-\d+)\b\s*(.*)$")
DECISION_HEADER = re.compile(r"^##\s+(D-\d+)\b\s*(.*)$")

MODES = ("quick", "standard", "full")
# Files that can carry a scenario test. Rust keeps tests inline (`#[test]` in `src/*.rs`),
# so its files need no "test" in the path; everything else does.
TEST_SUFFIXES = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".rs"}
INLINE_TEST_SUFFIXES = {".rs"}
STRICT_MODES = ("standard", "full")
NO_RULES = "новых правил нет"
NO_DECISIONS = "вопросов по бизнес-логике не возникало"
RULE_FIELDS = ("Требование", "Проверка")
DECISION_FIELDS = ("Вопрос", "Ответ")
# Why the field matters, so the error message says what to write instead of just "empty".
FIELD_HINTS = {
    ("R", "Требование"): "обязывающее правило без него не проверить",
    ("R", "Проверка"): "тест, команда или `не проверяется: <причина>`",
    ("D", "Вопрос"): "без исходного вопроса ответ нечем объяснить",
    ("D", "Ответ"): "решение, по которому изменено поведение",
}


def scenario_key(uc_id, number):
    """Traceability key: UC-4.S1 → uc4s1 (also matched as uc-4-s1 / uc_4_s1 in tests)."""
    return f"uc{uc_id.split('-')[1]}s{number}"


def read(path):
    return path.read_text(encoding="utf-8")


def parse_delta(text, path):
    """Return ({blocks}, [problems]). A block is one `## OP UC-n title` section."""
    blocks, problems, current = [], [], None
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        header = UC_HEADER.match(line)
        if header:
            current = {
                "op": header.group(1),
                "id": header.group(2),
                "title": header.group(3).strip(),
                "line": number,
                "file": str(path),
                "fields": {},
                "scenarios": [],
            }
            blocks.append(current)
            continue
        if line.startswith("## ") and not BASE_HEADER.match(line):
            current = None  # an ordinary section ends the block
            continue
        if current is None:
            continue
        scenario = SCENARIO.match(line)
        if scenario:
            current["scenarios"].append(
                {"uc": scenario.group(1), "number": int(scenario.group(2)),
                 "text": scenario.group(3).strip(), "line": number}
            )
            continue
        if line.strip().startswith("- не тестируется:"):
            problems.append(f"{path}:{number}: пометка на весь UC недопустима — "
                            f"добавь `{UNTESTED} <причина>` к строке конкретного сценария")
            continue
        field = FIELD.match(line)
        if field:
            name = field.group(1).strip()
            value = field.group(2).strip()
            if name:
                if name in ("Автотесты", "Gherkin") and name in current["fields"]:
                    problems.append(f"{path}:{number}: поле «{name}» объявлено дважды")
                current["fields"][name] = value
    return blocks, problems


def parse_base(text):
    """Return {UC-4: (title, body_lines)} for the current truth of one capability."""
    sections, current, title = {}, None, ""
    for raw in text.splitlines():
        header = BASE_HEADER.match(raw.rstrip())
        if header:
            current = header.group(1)
            title = header.group(2).strip()
            sections[current] = (title, [raw])
        elif raw.startswith("## "):
            current = None
        elif current is not None:
            sections[current][1].append(raw)
    return sections


def base_hash(section):
    """Short digest of one base block; `parse_base` gives `(title, lines)`."""
    return hashlib.sha256("\n".join(section[1]).strip().encode("utf-8")).hexdigest()[:12]


def check_base_binding(block, sections, where, capability):
    """Return a problem when a MODIFIED delta is not bound to the base block it read.

    Without the binding `MODIFIED` only proves the id exists, so a delta written against an
    older base silently overwrites whatever the block says now.
    """
    if block["op"] != "MODIFIED":
        return None
    expected = base_hash(sections[block["id"]])
    if block["fields"].get(BASE_FIELD, "").strip() == expected:
        return None
    return (f"{where}: MODIFIED {block['id']} не привязан к текущему блоку spec/{capability}.md — "
            f"впиши `- **{BASE_FIELD}**: {expected}`, а если блок изменился после написания "
            "дельты, перечитай его и перепиши дельту")


def check_blocks(blocks, base, capability, tests, allow_open_questions,
                 require_traceability=True):
    problems = []
    seen = {}
    for block in blocks:
        where = f"{block['file']}:{block['line']}"
        op, uc_id = block["op"], block["id"]
        if uc_id in seen:
            problems.append(f"{where}: {uc_id} объявлен дважды в изменении "
                            f"(первый раз в {seen[uc_id]}) — оставь один блок")
            continue
        seen[uc_id] = where
        if op != "REMOVED" and not block["title"]:
            problems.append(f"{where}: у {op} {uc_id} нет названия — допиши `## {op} {uc_id} <название>`")
        for name in REQUIRED_FIELDS[op]:
            if not block["fields"].get(name):
                problems.append(f"{where}: у {op} {uc_id} пустое поле «{name}» — "
                                f"это то, по чему ревьюер поймёт, что должно работать")
        priority = block["fields"].get("Критичность", "").strip().lower()
        if op != "REMOVED" and priority and priority not in PRIORITIES:
            problems.append(f"{where}: Критичность «{priority}» вне critical|major|minor")
        if "Gherkin" in block["fields"]:
            refs = [x.strip() for x in block["fields"]["Gherkin"].split(",")]
            if (not all(re.fullmatch(r"SC-\d+", x) for x in refs) or len(refs) != len(set(refs))
                    or block["scenarios"] or "Автотесты" in block["fields"] or op == "REMOVED"):
                problems.append(f"{where}: неверные или смешанные ссылки Gherkin")
        elif op in ("ADDED", "MODIFIED") and not block["scenarios"]:
            problems.append(f"{where}: у {op} {uc_id} нет ни одного сценария — "
                            f"добавь строку `- {uc_id}.S1 <условие> → <наблюдаемый исход>`")
        selected = None
        if "Автотесты" in block["fields"]:
            value = block["fields"]["Автотесты"].strip()
            selected = set()
            if value != "нет":
                valid_scenarios = {f"{s['uc']}.S{s['number']}" for s in block["scenarios"]}
                for item in value.split(","):
                    scenario_id = item.strip()
                    if not re.fullmatch(r"UC-\d+\.S[1-9]\d*", scenario_id):
                        problems.append(f"{where}: неверное значение поля «Автотесты»: {scenario_id!r}")
                    elif scenario_id in selected:
                        problems.append(f"{where}: сценарий {scenario_id} повторён в поле «Автотесты»")
                    elif scenario_id not in valid_scenarios or not scenario_id.startswith(f"{uc_id}."):
                        problems.append(f"{where}: сценарий {scenario_id} в поле «Автотесты» не принадлежит {uc_id}")
                    else:
                        selected.add(scenario_id)
        seen_scenarios = set()
        for scenario in block["scenarios"]:
            scenario_id = f"{scenario['uc']}.S{scenario['number']}"
            scenario_where = f"{block['file']}:{scenario['line']}"
            if scenario["uc"] != uc_id:
                problems.append(f"{scenario_where}: сценарий {scenario_id} лежит в блоке {uc_id}")
            if scenario_id in seen_scenarios:
                problems.append(f"{scenario_where}: сценарий {scenario_id} объявлен дважды")
            seen_scenarios.add(scenario_id)
            behavior, waiver, reason = scenario["text"].partition(UNTESTED)
            if not behavior.partition("→")[2].strip():
                problems.append(f"{scenario_where}: сценарий {scenario_id} "
                                "без «→ <наблюдаемый исход>»")
            if waiver and not reason.strip():
                problems.append(f"{scenario_where}: сценарий {scenario_id}: "
                                "у пометки «не тестируется» нет причины")
            needs_test = (scenario_id in selected if selected is not None
                          else priority in TRACEABLE and not reason.strip())
            if op != "REMOVED" and require_traceability and needs_test:
                key = scenario_key(scenario["uc"], scenario["number"])
                if key not in tests:
                    problems.append(f"{scenario_where}: сценарий {scenario_id} "
                                    f"(Критичность {priority}) не найден ни в одном тесте — "
                                    f"назови тест `{key}` или добавь `{UNTESTED} <причина>` "
                                    "в конец строки этого сценария")
        if op == "ADDED" and uc_id in base:
            problems.append(f"{where}: {uc_id} уже есть в spec/{capability}.md — "
                            f"используй MODIFIED, иначе получишь два разных требования с одним ID")
        if op in ("MODIFIED", "REMOVED") and uc_id not in base:
            problems.append(f"{where}: {op} {uc_id}, но в spec/{capability}.md такого UC нет — "
                            f"используй ADDED или исправь ID")
        if op == "MODIFIED" and uc_id in base:
            problem = check_base_binding(block, base, where, capability)
            if problem:
                problems.append(problem)
    return problems


def check_open_questions(change_dir):
    problems = []
    for path in sorted(change_dir.glob("*.md")):
        if not path.is_file():
            continue  # The project-file or delta check reports invalid paths.
        try:
            lines = read(path).splitlines()
        except OSError as exc:
            problems.append(f"{path}: не удалось прочитать файл: {exc}")
            continue
        for number, line in enumerate(lines, start=1):
            if OPEN_QUESTION in line:
                problems.append(f"{path}:{number}: открытый вопрос не закрыт — "
                                f"ответь на него и убери маркер {OPEN_QUESTION}")
    return problems


def collect_test_ids(root):
    """Traceability keys found in test-ish files; spec/, .pi/, spike/ never count."""
    keys, skip = set(), {".git", "node_modules", ".venv", "venv", ".pi", "spike", "spec",
                         "dist", "build", "__pycache__"}
    pattern = re.compile(r"uc[-_ ]?(\d+)[-_. ]?s(\d+)", re.IGNORECASE)
    # os.walk(followlinks=True) instead of rglob: a linked test directory (a project linked
    # into the session cwd) must still count, otherwise every scenario looks untested there.
    seen = set()
    for directory, subdirs, files in os.walk(root, followlinks=True):
        real = os.path.realpath(directory)
        if real in seen:
            subdirs[:] = []
            continue
        seen.add(real)
        here = Path(directory)
        subdirs[:] = [name for name in subdirs if name not in skip]
        for name in files:
            path = here / name
            if path.suffix not in TEST_SUFFIXES:
                continue
            parts = path.relative_to(root).parts if path.is_relative_to(root) else path.parts
            if path.suffix not in INLINE_TEST_SUFFIXES and not any(
                "test" in part.lower() for part in parts
            ):
                continue
            for match in pattern.finditer(read(path)):
                keys.add(f"uc{match.group(1)}s{match.group(2)}")
    return keys


def parse_typed(text, header):
    """Blocks of `## R-1` / `## D-1` with their `Поле: значение` lines, in file order."""
    blocks, current = [], None
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        head = header.match(line)
        if head:
            current = {"id": head.group(1), "title": head.group(2).strip(),
                       "line": number, "fields": {}}
            blocks.append(current)
            continue
        if line.startswith("## "):
            current = None
            continue
        if current is None:
            continue
        field = FIELD.match(line)
        if field and field.group(1).strip():
            current["fields"][field.group(1).strip()] = field.group(2).strip()
    return blocks


def check_typed(path, text, header, required, kind, empty_marker):
    """Structural check of a rules/decisions file; `text` is already read."""
    blocks = parse_typed(text, header)
    problems, seen = [], set()
    for block in blocks:
        where = f"{path}:{block['line']}"
        if block["id"] in seen:
            problems.append(f"{where}: {block['id']} объявлен дважды — оставь один блок")
            continue
        seen.add(block["id"])
        if not block["title"]:
            problems.append(f"{where}: у {block['id']} нет названия — "
                            f"допиши `## {block['id']} <название>`")
        for name in required:
            if not block["fields"].get(name):
                problems.append(f"{where}: у {block['id']} пустое поле «{name}» — "
                                f"{FIELD_HINTS.get((kind, name), 'заполни его')}")
    if not blocks and empty_marker not in text:
        problems.append(f"{path}: нет ни одной записи «## {kind}-1» и нет строки «- {empty_marker}» — "
                        f"запиши её или признай, что записей нет")
    return problems


def check_project_files(root, change_dir, mode, check_existing=False, rules_only=False):
    """Validate project files; require both only for the legacy strict modes."""
    required = mode in STRICT_MODES
    if not required and not check_existing:
        return []
    problems = []
    files = (
        (root / "spec" / "rules.md", RULES_HEADER, RULE_FIELDS, "R", NO_RULES),
        (change_dir / "decisions.md", DECISION_HEADER, DECISION_FIELDS, "D", NO_DECISIONS),
    )
    for path, header, fields, kind, empty_marker in files[:1] if rules_only else files:
        try:
            path.lstat()
        except FileNotFoundError:
            if required:
                problems.append(f"{path}: файла нет — создай файл или укажи «- {empty_marker}»")
            continue
        except OSError as exc:
            problems.append(f"{path}: не удалось проверить файл: {exc}")
            continue
        try:
            if not path.is_file():
                problems.append(f"{path}: ожидается обычный файл")
            else:
                problems.extend(check_typed(path, read(path), header, fields, kind, empty_marker))
        except OSError as exc:
            problems.append(f"{path}: не удалось прочитать файл: {exc}")
    return problems


def effective_text(root, change, cap_name, blocks, base_sections):
    """Current truth plus the delta, as the code will behave after acceptance."""
    lines, bodies = [], dict(base_sections)
    for block in blocks:
        bodies[block["id"]] = (block["title"], [f"## {block['id']} {block['title']}".rstrip()])
        if block["op"] != "REMOVED":
            bodies[block["id"]][1].extend(render_block(block).splitlines())
    for uc_id in sorted(bodies, key=lambda value: int(value.split("-")[1])):
        if uc_id in [block["id"] for block in blocks if block["op"] == "REMOVED"]:
            continue
        lines.extend(bodies[uc_id][1])
    return "\n".join(lines).strip() + "\n"


def render_block(block):
    out = []
    for name, value in block["fields"].items():
        if name != BASE_FIELD:  # the binding belongs to the delta, not to the current truth
            out.append(f"- **{name}**: {value}")
    if "Gherkin" not in block["fields"]:
        out.append("### Сценарии")
    for scenario in block["scenarios"]:
        out.append(f"- {scenario['uc']}.S{scenario['number']} {scenario['text']}")
    return "\n".join(out)


def run(change, root=None, effective=False, allow_open_questions=False,
        require_traceability=False, mode="standard", check_existing_project_files=False,
        project_rules_only=False):
    root = Path(root or ".").resolve()
    change_dir = root / "spec" / "changes" / change
    if project_rules_only:
        problems = check_project_files(root, change_dir, "quick", True, rules_only=True)
        if problems:
            for problem in problems:
                print(problem)
            return 1
        print("spec_check: существующие правила проекта проверены")
        return 0
    if not change_dir.is_dir():
        print(f"spec_check: нет каталога {change_dir} — спека изменения не создана")
        return 1
    problems = []
    if not (change_dir / "intent.md").is_file():
        problems.append(f"{change_dir}/intent.md: файла нет — зачем и что решаем не записано")
    problems.extend(check_project_files(root, change_dir, mode, check_existing_project_files))
    if not allow_open_questions:
        problems.extend(check_open_questions(change_dir))
    tests = collect_test_ids(root)
    touched = []
    for path in sorted(change_dir.glob("*.md")):
        if path.name in ("intent.md", "decisions.md"):
            continue
        if not path.is_file():
            problems.append(f"{path}: ожидается обычный файл дельты")
            continue
        capability = path.stem
        base_path = root / "spec" / f"{capability}.md"
        base_sections = parse_base(read(base_path)) if base_path.is_file() else {}
        blocks, parse_problems = parse_delta(read(path), path)
        problems.extend(parse_problems)
        if not blocks:
            problems.append(f"{path}: нет ни одного блока `## ADDED|MODIFIED|REMOVED UC-n`")
            continue
        problems.extend(check_blocks(blocks, base_sections, capability, tests,
                                    allow_open_questions, require_traceability))
        touched.append((capability, blocks, base_sections))
        if effective:
            print(f"# spec/{capability}.md (с изменением {change})")
            print(effective_text(root, change, capability, blocks, base_sections))
    if any("Gherkin" in b["fields"] for _, blocks, _ in touched for b in blocks):
        if not (root / "spec/scenarios.yaml").is_file():
            problems.append("Gherkin требует spec/scenarios.yaml и Scenario Gate")
    if mode in STRICT_MODES and not touched:
        problems.append(f"{change_dir}: нужна хотя бы одна дельта с блоком UC")
    if problems:
        for problem in problems:
            print(problem)
        print(f"spec_check: {len(problems)} проблем(ы) в изменении {change}")
        return 1
    if not effective:
        caps = ", ".join(capability for capability, _, _ in touched)
        print(f"spec_check: изменение {change} согласовано ({caps})")
    return 0


def run_selftest():
    """Build a tiny repo in memory and prove the checks and the merge agree."""
    import tempfile

    failures = []

    def expect(name, condition, detail=""):
        if not condition:
            failures.append(f"{name} {detail}".strip())

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "spec").mkdir()
        (root / "spec" / "billing.md").write_text(
            "## UC-1 Старый счёт\n- **Критичность**: major\n", encoding="utf-8")
        change = root / "spec" / "changes" / "add-invoices"
        change.mkdir(parents=True)
        (change / "intent.md").write_text("## Зачем\nНужны счета.\n", encoding="utf-8")
        good = (
            "## ADDED UC-2 Счёт\n- **Критичность**: major\n- **Актор**: бухгалтер\n"
            "- **Цель**: выставить счёт\n- **Гарантия успеха**: счёт в статусе sent\n"
            "- **Минимальная гарантия**: счёт создан\n### Сценарии\n"
            "- UC-2.S1 нет счёта → счёт создан и отправлен\n"
        )
        modified = (
            "## MODIFIED UC-1 Старый счёт\n- **Критичность**: major\n- **Актор**: бухгалтер\n"
            "- **Цель**: выставить счёт\n- **Гарантия успеха**: счёт в статусе sent\n"
            "- **Минимальная гарантия**: счёт создан\n### Сценарии\n"
            "- UC-1.S1 нет счёта → счёт создан и отправлен\n"
        )
        (change / "billing.md").write_text(good, encoding="utf-8")
        tests = root / "tests"
        tests.mkdir()
        (tests / "test_billing.py").write_text("def test_uc2s1(): pass\n", encoding="utf-8")
        expect("structural-pass-without-tests", run("add-invoices", root, mode="quick") == 0)
        expect("clean-pass", run("add-invoices", root, require_traceability=True, mode="quick") == 0)
        expect("effective", "UC-2" in effective_text(
            root, "add-invoices", "billing", *parse_delta(good, Path("billing.md"))[:1],
            parse_base(read(root / "spec" / "billing.md"))))

        expect("standard-needs-rules", run("add-invoices", root) == 1)
        (root / "spec" / "rules.md").write_text(f"# Правила проекта\n\n- {NO_RULES}\n",
                                                 encoding="utf-8")
        expect("standard-needs-decisions", run("add-invoices", root) == 1)
        (change / "decisions.md").write_text(f"- {NO_DECISIONS}\n", encoding="utf-8")
        expect("standard-passes-with-empty-markers", run("add-invoices", root) == 0)
        (change / "billing.md").unlink()
        for mode in STRICT_MODES:
            expect(f"{mode}-needs-capability-delta", run("add-invoices", root, mode=mode) == 1)
        (change / "billing.md").write_text(good, encoding="utf-8")
        (root / "spec" / "rules.md").write_text(
            "## R-1 Коды возврата\n- **Требование**: 0 — успех.\n- **Проверка**: тест r1\n",
            encoding="utf-8")
        (change / "decisions.md").write_text(
            "## D-1 Числовая колонка\n- **Вопрос**: смесь чисел и текста?\n"
            "- **Ответ**: отказ с номером строки.\n", encoding="utf-8")
        expect("rules-and-decisions-pass", run("add-invoices", root) == 0)
        (root / "spec" / "rules.md").write_text(
            "## R-1 Коды возврата\n- **Требование**: 0 — успех.\n", encoding="utf-8")
        expect("rule-without-check-fails", run("add-invoices", root) == 1)
        (root / "spec" / "rules.md").write_text(f"- {NO_RULES}\n", encoding="utf-8")
        (change / "decisions.md").write_text("## D-1 Без ответа\n- **Вопрос**: что?\n",
                                             encoding="utf-8")
        expect("decision-without-answer-fails", run("add-invoices", root) == 1)
        (change / "decisions.md").write_text(f"- {NO_DECISIONS}\n", encoding="utf-8")

        (change / "billing.md").write_text(good + "\n## ADDED UC-1 Дубль\n", encoding="utf-8")
        expect("duplicate-id-fails", run("add-invoices", root, mode="quick") == 1)
        (change / "billing.md").write_text(
            good.replace("→ счёт создан и отправлен", "работает корректно"), encoding="utf-8")
        expect("no-observable-outcome-fails", run("add-invoices", root, mode="quick") == 1)
        for name, old, new in (
            ("empty-outcome", "счёт создан и отправлен", ""),
            ("waiver-is-not-an-outcome", "счёт создан и отправлен", "; не тестируется: нет SMTP"),
            ("empty-waiver", "счёт создан и отправлен", "счёт создан; не тестируется:"),
            ("duplicate-scenario", "счёт создан и отправлен",
             "счёт создан\n- UC-2.S1 сбой → счёт сохранён"),
            ("legacy-waiver", "### Сценарии", "- не тестируется: нет SMTP\n### Сценарии"),
        ):
            (change / "billing.md").write_text(good.replace(old, new), encoding="utf-8")
            expect(f"{name}-fails", run("add-invoices", root, mode="quick") == 1)

        waived = good + "- UC-2.S2 SMTP недоступен → сбой виден; не тестируется: нет реального SMTP\n"
        delta = change / "billing.md"
        delta.write_text(waived, encoding="utf-8")
        expect("waiver-with-tested-sibling-passes",
               run("add-invoices", root, require_traceability=True, mode="quick") == 0)
        delta.write_text(waived + "- UC-2.S3 повтор → дубля нет\n", encoding="utf-8")
        expect("waiver-does-not-exempt-other-scenarios",
               run("add-invoices", root, require_traceability=True, mode="quick") == 1)
        blocks, _ = parse_delta(waived, delta)
        expect("waiver-remains-on-scenario-in-rendering",
               "- UC-2.S2 SMTP недоступен → сбой виден; не тестируется: нет реального SMTP"
               in render_block(blocks[0]))
        (change / "billing.md").write_text(good + f"\n{OPEN_QUESTION} кто платит?\n", encoding="utf-8")
        expect("open-question-fails", run("add-invoices", root, mode="quick") == 1)
        expect("open-question-allowed",
               run("add-invoices", root, allow_open_questions=True, mode="quick") == 0)
        # MODIFIED is bound to the base block it was written against.
        base_sections = parse_base(read(root / "spec" / "billing.md"))
        head, _, tail = modified.partition("\n")
        delta.write_text(modified, encoding="utf-8")
        expect("modified-without-base-fails", run("add-invoices", root, mode="quick") == 1)
        delta.write_text(f"{head}\n- **{BASE_FIELD}**: 000000000000\n{tail}", encoding="utf-8")
        expect("modified-with-stale-base-fails", run("add-invoices", root, mode="quick") == 1)
        bound = f"{head}\n- **{BASE_FIELD}**: {base_hash(base_sections['UC-1'])}\n{tail}"
        delta.write_text(bound, encoding="utf-8")
        expect("modified-with-current-base-passes", run("add-invoices", root, mode="quick") == 0)
        expect("base-binding-stays-out-of-current-truth",
               BASE_FIELD not in effective_text(root, "add-invoices", "billing",
                                                parse_delta(bound, delta)[0], base_sections))

        (change / "billing.md").write_text(good, encoding="utf-8")
        (tests / "test_billing.py").unlink()
        expect("missing-test-fails",
               run("add-invoices", root, require_traceability=True, mode="quick") == 1)
        expect("structural-ignores-traceability", run("add-invoices", root, mode="quick") == 0)
        expect("missing-change-fails", run("nope", root, mode="quick") == 1)

        # Rust: inline `#[test] fn uc2s1_...` in src/lib.rs must count, a Python file whose
        # path says nothing about tests must not.
        (root / "src").mkdir()
        (root / "src" / "lib.rs").write_text(
            "#[test]\nfn uc2s1_discount_applied() {}\n", encoding="utf-8")
        expect("rust-inline-test-counts", "uc2s1" in collect_test_ids(root))
        (root / "src" / "pricing.py").write_text("def uc3s1(): pass\n", encoding="utf-8")
        expect("python-outside-tests-ignored",
               "uc3s1" not in collect_test_ids(root)
               and "uc2s1" in collect_test_ids(root))
        (root / "src" / "pricing.py").unlink()
        (root / "src" / "lib.rs").unlink()
    for failure in failures:
        print(f"SELFTEST FAIL {failure}")
    if failures:
        return 1
    print("SELFTEST OK")
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Structural check of a declarative spec change.")
    parser.add_argument("--change", help="change identifier, spec/changes/<change>/")
    parser.add_argument("--root", default=".", help="project root")
    parser.add_argument("--effective", action="store_true",
                        help="print spec/<capability>.md as it will look after acceptance")
    parser.add_argument("--allow-open-questions", action="store_true",
                        help="tolerate [НУЖНО УТОЧНЕНИЕ] markers (spike/exploration only)")
    parser.add_argument("--require-traceability", action="store_true",
                        help="check selected Автотесты IDs, or legacy critical/major scenarios")
    parser.add_argument("--check-existing-project-files", action="store_true",
                        help="validate existing rules and change decisions without requiring them")
    parser.add_argument("--project-rules-only", action="store_true",
                        help="validate existing project rules without requiring a change spec")
    parser.add_argument("--mode", choices=MODES, default="standard",
                        help="pipeline mode; standard/full additionally require spec/rules.md "
                             "and the change's decisions.md (default: standard)")
    parser.add_argument("--selftest", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.selftest:
        return run_selftest()
    if not args.change:
        print("spec_check: нужен --change <id>", file=sys.stderr)
        return 2
    return run(args.change, args.root, args.effective, args.allow_open_questions,
               args.require_traceability, args.mode, args.check_existing_project_files,
               args.project_rules_only)


if __name__ == "__main__":
    sys.exit(main())
