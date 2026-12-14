"""D-9 / UC-5.S5 через настоящий CLI spec_check.py.

Ожидания взяты из spec/changes/risk-based-dev-pipeline/decisions.md (D-9),
pipeline.md (UC-5.S5) и references/spec-format.md (грамматика R- и D-блоков),
а не из поведения скрипта. Каждый кейс пишет собственные spec/changes/<task>/
(включая decisions.md изменения), spec/rules.md и, где это нужно для контроля,
spec/decisions.md в отдельный временный root, поэтому рабочий spec репозитория в
проверке не участвует.
"""

import re
import subprocess
import sys
import textwrap
from pathlib import Path

SPEC_CHECK = Path(__file__).resolve().parents[1] / "scripts" / "spec_check.py"
TASK = "risk-d9"
FLAG = "--check-existing-project-files"

INTENT = """\
## Зачем

Проверка имеющихся проектных артефактов на изолированном root.

## Решение

Дельта одной capability плюс существующие spec/rules.md и decisions.md.

## Отвергнутые варианты

Нет.

## Границы

Проверяется только spec_check.py.

## Открытые вопросы

Нет.
"""

DELTA = """\
## ADDED UC-1 Задача 1
- **Критичность**: major
- **Актор**: разработчик
- **Цель**: получить наблюдаемый результат
- **Гарантия успеха**: результат наблюдаем
- **Минимальная гарантия**: ошибка видна, данные не потеряны
- **Автотесты**: нет
### Сценарии
- UC-1.S1 условие верно → результат виден
"""

VALID_RULES = """\
## R-1 Сохранность прежнего состояния
- **Требование**: состояние не переписывается при чтении.
- **Проверка**: автоматическая проверка `r1`.
- **Источник**: change `demo`.
"""

VALID_DECISIONS = """\
## D-1 Что считать ответом
- **Вопрос**: что делать при отсутствии ответа?
- **Ответ**: отказать.
- **Почему**: молчание скрывает требование.
- **Влияет на**: UC-1.S1.
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")


def project(root: Path, *, rules: str | None = None, decisions: str | None = None) -> Path:
    """Минимальная валидная дельта; rules.md и decisions.md изменения — если заданы.

    `decisions` — это decisions.md ИЗМЕНЕНИЯ (spec/changes/<task>/decisions.md),
    как в D-9 и references/spec-format.md, а не проектный spec/decisions.md.
    """
    write(root / "spec" / "changes" / TASK / "intent.md", INTENT)
    write(root / "spec" / "changes" / TASK / "billing.md", DELTA)
    if rules is not None:
        write(root / "spec" / "rules.md", rules)
    if decisions is not None:
        write(root / "spec" / "changes" / TASK / "decisions.md", decisions)
    return root


def check(root: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SPEC_CHECK), "--change", TASK, "--mode", "quick", *extra],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def report(proc: subprocess.CompletedProcess) -> str:
    return f"exit={proc.returncode}\n{proc.stdout}{proc.stderr}"


def names(text: str, identifier: str) -> bool:
    """Назван ли в отчёте идентификатор правила или решения."""
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(identifier)}(?![0-9])", text) is not None


# --- UC-5.S5: имеющиеся файлы проверяются на формат -------------------------


def test_uc5s5_valid_existing_files_pass(tmp_path):
    """UC-5.S5: соответствующие формату spec/rules.md и decisions.md не блокируют."""
    project(tmp_path, rules=VALID_RULES, decisions=VALID_DECISIONS)
    proc = check(tmp_path, FLAG)
    text = report(proc)
    assert not re.search("unrecognized arguments", text), (
        f"opt-in проверка должна приниматься парсером:\n{text}"
    )
    assert proc.returncode == 0, f"валидные проектные файлы не должны блокировать:\n{text}"


def test_uc5s5_rules_format_violation_blocks_and_names_rule(tmp_path):
    """UC-5.S5: блок правил без обязательного поля Требование блокирует проверку."""
    project(
        tmp_path,
        rules="## R-9 Правило без требования\n- **Проверка**: тест `r9`\n",
        decisions=VALID_DECISIONS,
    )
    proc = check(tmp_path, FLAG)
    text = report(proc)
    assert not re.search("unrecognized arguments", text), (
        f"opt-in проверка должна приниматься парсером:\n{text}"
    )
    assert proc.returncode != 0, f"R-9 без поля Требование должен блокировать:\n{text}"
    assert names(text, "R-9"), f"отчёт должен назвать нарушенное правило R-9:\n{text}"


def test_uc5s5_decisions_format_violation_blocks_and_names_decision(tmp_path):
    """UC-5.S5 / D-9: испорченный decisions.md ИЗМЕНЕНИЯ блокирует даже при валидных правилах."""
    broken = "## D-1 Вопрос без ответа\n- **Вопрос**: что делать?\n- **Почему**: молчание опасно.\n"
    project(tmp_path, rules=VALID_RULES, decisions=broken)
    # Валидный проектный журнал не должен подменять испорченный файл изменения.
    write(tmp_path / "spec" / "decisions.md", VALID_DECISIONS)
    proc = check(tmp_path, FLAG)
    text = report(proc)
    assert not re.search("unrecognized arguments", text), (
        f"opt-in проверка должна приниматься парсером:\n{text}"
    )
    assert proc.returncode != 0, f"D-1 без поля Ответ должен блокировать:\n{text}"
    assert names(text, "D-1"), f"отчёт должен назвать нарушенное решение D-1:\n{text}"


def test_uc5s5_project_decisions_do_not_substitute_change_decisions(tmp_path):
    """D-9: проверяется decisions.md изменения; испорченный spec/decisions.md его не заменяет."""
    project(tmp_path, rules=VALID_RULES, decisions=VALID_DECISIONS)
    write(
        tmp_path / "spec" / "decisions.md",
        "## D-1 Вопрос без ответа\n- **Вопрос**: что делать?\n",
    )
    proc = check(tmp_path, FLAG)
    text = report(proc)
    assert not re.search("unrecognized arguments", text), (
        f"opt-in проверка должна приниматься парсером:\n{text}"
    )
    assert proc.returncode == 0, (
        f"валидный decisions.md изменения не должен блокировать из-за проектного журнала:\n{text}"
    )
    assert not names(text, "D-1"), (
        f"проектный spec/decisions.md не входит в проверку UC-5.S5 и не должен называться:\n{text}"
    )


def test_uc5s5_required_fields_only_pass(tmp_path):
    """UC-5.S5: полные блоки R и D без необязательных полей проходят (контроль)."""
    project(
        tmp_path,
        rules="## R-7 Предел времени\n- **Требование**: команда укладывается в 30 с.\n- **Проверка**: тест `r7`.\n",
        decisions="## D-2 Область проверки\n- **Вопрос**: что проверять?\n- **Ответ**: только формат.\n- **Почему**: смысл проверяет ведущий.\n",
    )
    proc = check(tmp_path, FLAG)
    assert proc.returncode == 0, f"обязательные поля на месте — блокировки нет:\n{report(proc)}"


# --- UC-5.S5: отсутствие файлов не блокирует --------------------------------


def test_uc5s5_missing_project_files_do_not_block(tmp_path):
    """UC-5.S5: отсутствие spec/rules.md и decisions.md само по себе не блокирует."""
    project(tmp_path)
    proc = check(tmp_path, FLAG)
    text = report(proc)
    assert not re.search("unrecognized arguments", text), (
        f"opt-in проверка должна приниматься парсером:\n{text}"
    )
    assert proc.returncode == 0, f"отсутствующие проектные файлы не должны требоваться:\n{text}"


def test_uc5s5_one_missing_file_does_not_block_but_present_one_is_checked(tmp_path):
    """UC-5.S5: отсутствующий файл не требуется, имеющийся — всё равно проверяется."""
    project(tmp_path, rules=VALID_RULES)
    ok = check(tmp_path, FLAG)
    assert ok.returncode == 0, f"отсутствующий decisions.md не блокирует:\n{report(ok)}"

    write(tmp_path / "spec" / "rules.md", "## R-9 Правило без требования\n- **Проверка**: тест `r9`\n")
    broken = check(tmp_path, FLAG)
    text = report(broken)
    assert broken.returncode != 0, f"имеющийся spec/rules.md обязан проверяться:\n{text}"
    assert names(text, "R-9"), f"отчёт должен назвать нарушенное правило R-9:\n{text}"


def test_uc5s5_placeholder_lines_are_valid(tmp_path):
    """Формат spec-format.md: одиночные строки-заглушки допустимы."""
    project(
        tmp_path,
        rules="- новых правил нет\n",
        decisions="- вопросов по бизнес-логике не возникало\n",
    )
    proc = check(tmp_path, FLAG)
    assert proc.returncode == 0, f"строки-заглушки не должны блокировать:\n{report(proc)}"


# --- Обратная совместимость: без нового признака поведение прежнее ----------


def test_legacy_quick_without_flag_keeps_previous_behavior(tmp_path):
    """Backward compatibility: старый вызов spec_check не проверяет проектные файлы."""
    project(
        tmp_path,
        rules="## R-9 Правило без требования\n- **Проверка**: тест `r9`\n",
        decisions="## D-1 Вопрос без ответа\n- **Вопрос**: что делать?\n",
    )
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        f"без opt-in признака прежнее поведение сохраняется:\n{report(proc)}"
    )
