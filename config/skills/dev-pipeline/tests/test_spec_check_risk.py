"""Выбор сценариев для автотестов UC-5 через настоящий CLI spec_check.py.

Ожидания взяты из spec/changes/risk-based-dev-pipeline/pipeline.md (UC-5.S1-S3)
и spec/rules.md R-3, а не из поведения скрипта. Каждый кейс пишет собственные
spec/changes/<task>/intent.md, дельту capability и tests/test_*.py в отдельный
временный root, поэтому рабочий spec репозитория в проверке не участвует.
"""

import re
import subprocess
import sys
import textwrap
from pathlib import Path

SPEC_CHECK = Path(__file__).resolve().parents[1] / "scripts" / "spec_check.py"
TASK = "risk-uc5"

INTENT = """\
## Зачем

Проверка трассировки сценариев на изолированном root.

## Решение

Дельта одной capability объявляет сценарии и выбор автотестов.

## Отвергнутые варианты

Нет.

## Границы

Проверяется только spec_check.py.

## Открытые вопросы

Нет.
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")


def uc(
    uc_id: str,
    *,
    criticality: str = "critical",
    auto: str | None = None,
    scenarios: list[tuple[str, str]],
) -> str:
    """Блок дельты одного UC; auto=None означает отсутствие поля Автотесты."""
    lines = [
        f"## ADDED UC-{uc_id} Задача {uc_id}",
        f"- **Критичность**: {criticality}",
        "- **Актор**: разработчик",
        "- **Цель**: получить наблюдаемый результат",
        "- **Гарантия успеха**: результат наблюдаем",
        "- **Минимальная гарантия**: ошибка видна, данные не потеряны",
    ]
    if auto is not None:
        lines.append(f"- **Автотесты**: {auto}")
    lines.append("### Сценарии")
    for n, (condition, outcome) in enumerate(scenarios, start=1):
        lines.append(f"- UC-{uc_id}.S{n} {condition} → {outcome}")
    return "\n".join(lines) + "\n"


def change(root: Path, body: str, capability: str = "billing") -> None:
    write(root / "spec" / "changes" / TASK / "intent.md", INTENT)
    write(root / "spec" / "changes" / TASK / f"{capability}.md", body)


def plant_tests(root: Path, names: list[str]) -> None:
    write(
        root / "tests" / "test_scenarios.py",
        "".join(f"def {name}():\n    assert True\n\n" for name in names),
    )


def check(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(SPEC_CHECK),
            "--change",
            TASK,
            "--mode",
            "quick",
            "--require-traceability",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def report(proc: subprocess.CompletedProcess) -> str:
    return f"exit={proc.returncode}\n{proc.stdout}{proc.stderr}"


def names_scenario(text: str, uc_id: str, n: int) -> bool:
    """Найден ли в отчёте идентификатор сценария в любой принятой записи."""
    return re.search(rf"uc[-_. ]?{uc_id}[-_. ]?s{n}\b", text, re.IGNORECASE) is not None


def test_uc5s1_missing_listed_test_blocks_and_unlisted_scenario_is_not_required(tmp_path):
    """UC-5.S1: перечисленный в Автотесты сценарий без теста блокирует проверку."""
    change(
        tmp_path,
        uc("1", auto="UC-1.S1", scenarios=[("первое условие", "первый"), ("второе условие", "второй")]),
    )
    plant_tests(tmp_path, [])  # ни одного теста
    proc = check(tmp_path)
    text = report(proc)
    assert proc.returncode != 0, (
        f"отсутствие теста для перечисленного UC-1.S1 должно блокировать:\n{text}"
    )
    assert names_scenario(text, "1", 1), (
        f"отчёт должен назвать перечисленный UC-1.S1:\n{text}"
    )
    assert not names_scenario(text, "1", 2), (
        "UC-1.S2 не перечислен в Автотесты, поэтому не должен требоваться:"
        f"\n{text}"
    )


def test_uc5s1_unlisted_scenarios_may_lack_tests(tmp_path):
    """UC-5.S1: сценарий вне списка Автотесты может не иметь теста."""
    change(
        tmp_path,
        uc(
            "1",
            auto="UC-1.S1, UC-1.S3",
            scenarios=[
                ("первое условие", "первый"),
                ("второе условие", "второй"),
                ("третье условие", "третий"),
            ],
        ),
    )
    plant_tests(tmp_path, ["test_uc1s1_first", "test_uc1s3_third"])
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        "перечисленные S1/S3 покрыты тестами, а неперечисленный S2 не обязан "
        f"иметь тест:\n{report(proc)}"
    )


def test_uc5s2_no_autotests_means_no_machine_traceability(tmp_path):
    """UC-5.S2: `Автотесты: нет` снимает обязательную машинную трассировку."""
    change(
        tmp_path,
        uc("1", auto="нет", scenarios=[("первое условие", "первый"), ("второе условие", "второй")]),
    )
    plant_tests(tmp_path, [])
    proc = check(tmp_path)
    assert proc.returncode == 0, (
        f"`нет` не требует тестов для critical-сценариев:\n{report(proc)}"
    )


def test_uc5s2_invalid_autotests_lists_are_rejected(tmp_path):
    """UC-5.S2: неизвестный, повторный, пустой и неверно записанный список отклоняются."""
    cases = {
        "неизвестный сценарий": "UC-1.S1, UC-1.S9",
        "повторный идентификатор": "UC-1.S1, UC-1.S1",
        "пустой список": "",
        "неверный формат": "UC-1.S1, все",
    }
    for label, auto in cases.items():
        root = tmp_path / re.sub(r"\W+", "-", label)
        change(root, uc("1", auto=auto, scenarios=[("первое условие", "первый"), ("второе условие", "второй")]))
        # все сценарии покрыты тестами: единственная причина отказа — сам список
        plant_tests(root, ["test_uc1s1_first", "test_uc1s2_second"])
        proc = check(root)
        assert proc.returncode != 0, (
            f"{label}: недопустимое значение Автотесты {auto!r} должно отклоняться:\n{report(proc)}"
        )


def test_uc5s3_without_field_old_traceability_still_applies(tmp_path):
    """UC-5.S3: без поля Автотесты critical-сценарии по-прежнему требуют тест или причину."""
    missing = tmp_path / "missing"
    change(
        missing,
        uc("1", scenarios=[("первое условие", "первый"), ("второе условие", "второй")]),
    )
    plant_tests(missing, ["test_uc1s1_first"])
    proc = check(missing)
    text = report(proc)
    assert proc.returncode != 0, (
        f"без теста и без причины UC-1.S2 должен блокироваться:\n{text}"
    )
    assert names_scenario(text, "1", 2), f"отчёт должен назвать UC-1.S2:\n{text}"

    exempt = tmp_path / "exempt"
    change(
        exempt,
        uc(
            "1",
            scenarios=[
                ("первое условие", "первый"),
                ("второе условие", "второй; не тестируется: нет доступа к среде"),
            ],
        ),
    )
    plant_tests(exempt, ["test_uc1s1_first"])
    proc = check(exempt)
    assert proc.returncode == 0, (
        f"причина на строке сценария освобождает только его:\n{report(proc)}"
    )


def test_uc5s3_list_must_reference_scenarios_of_its_own_uc(tmp_path):
    """UC-5.S3: список не может ссылаться на сценарии другого UC."""
    body = uc("1", auto="UC-2.S1", scenarios=[("первое условие", "первый")]) + "\n" + uc(
        "2", scenarios=[("первое условие", "первый")]
    )
    change(tmp_path, body)
    plant_tests(tmp_path, ["test_uc1s1_first", "test_uc2s1_first"])
    proc = check(tmp_path)
    text = report(proc)
    assert proc.returncode != 0, (
        f"Автотесты UC-1 не могут ссылаться на UC-2.S1:\n{text}"
    )
    assert names_scenario(text, "2", 1) or "автотест" in text.lower(), (
        f"отчёт должен объяснить недопустимую ссылку:\n{text}"
    )
