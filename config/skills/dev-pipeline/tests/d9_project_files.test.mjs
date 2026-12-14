// D-9 / UC-5.S5: `--check-existing-project-files` валидирует СУЩЕСТВУЮЩИЕ
// spec/rules.md и spec/changes/<task>/decisions.md, не требуя создавать
// отсутствующие. Оракул — decisions.md (D-9) и pipeline.md (UC-5.S5): путь,
// который существует, но не является обычным файлом (каталог, висячая ссылка),
// нельзя молча считать отсутствующим — это скрывает нарушение формата.
// Отсутствие пути по-прежнему допускается.
//
// Фикстура (валидные intent/дельта/rules/decisions) взята из уже проверенного
// набора tests/test_spec_check_existing_files.py, а не из реализации скрипта.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

const SPEC_CHECK = fileURLToPath(new URL("../scripts/spec_check.py", import.meta.url));
const TASK = "risk-d9";

const INTENT = `## Зачем

Проверка имеющихся проектных артефактов на изолированном root.

## Решение

Дельта одной capability плюс существующие spec/rules.md и decisions.md.

## Отвергнутые варианты

Нет.

## Границы

Проверяется только spec_check.py.

## Открытые вопросы

Нет.
`;

const DELTA = `## ADDED UC-1 Задача 1
- **Критичность**: major
- **Актор**: разработчик
- **Цель**: получить наблюдаемый результат
- **Гарантия успеха**: результат наблюдается
- **Минимальная гарантия**: ошибка видна, данные не потеряны
- **Автотесты**: нет
### Сценарии
- UC-1.S1 условие верно → результат виден
`;

const VALID_RULES = `## R-1 Сохранность прежнего состояния
- **Требование**: состояние не переписывается при чтении.
- **Проверка**: автоматическая проверка \`r1\`.
- **Источник**: change \`demo\`.
`;

const VALID_DECISIONS = `## D-1 Что считать ответом
- **Вопрос**: что делать при отсутствии ответа?
- **Ответ**: отказать.
- **Почему**: молчание скрывает требование.
- **Влияет на**: UC-1.S1.
`;

// Минимальная валидная дельта; проектные файлы добавляются точечно.
function project(t) {
  const root = mkdtempSync(join(tmpdir(), "dp-d9-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const change = join(root, "spec", "changes", TASK);
  mkdirSync(change, { recursive: true });
  writeFileSync(join(change, "intent.md"), INTENT);
  writeFileSync(join(change, "billing.md"), DELTA);
  return {
    root,
    rules: join(root, "spec", "rules.md"),
    decisions: join(change, "decisions.md"),
  };
}

function check(root) {
  const proc = spawnSync(
    "python3",
    [SPEC_CHECK, "--change", TASK, "--mode", "quick", "--check-existing-project-files"],
    { cwd: root, encoding: "utf8" },
  );
  return { status: proc.status, text: `exit=${proc.status}\n${proc.stdout}${proc.stderr}` };
}

// D-9 требует ОТКАЗ (диагностику), а не падение: неперехваченный traceback тоже
// завершает скрипт ненулевым кодом, но не сообщает, что́ именно не так с файлом.
function assertRefusal(res, pathText) {
  assert.notEqual(res.status, 0, `существующий не-файл обязан блокировать: ${res.text}`);
  assert.ok(res.text.includes(pathText), `отказ называет ${pathText}: ${res.text}`);
  assert.ok(!res.text.includes("Traceback"), `отказ — диагностика, а не падение: ${res.text}`);
}

test("d9: отсутствие spec/rules.md и decisions.md не блокирует проверку", (t) => {
  const { root } = project(t);
  const res = check(root);
  assert.equal(res.status, 0, `отсутствующие файлы допустимы: ${res.text}`);
});

test("d9: существующие валидные правила и решения проходят проверку (контроль фикстуры)", (t) => {
  const { root, rules, decisions } = project(t);
  writeFileSync(rules, VALID_RULES);
  writeFileSync(decisions, VALID_DECISIONS);
  const res = check(root);
  assert.equal(res.status, 0, `валидные файлы не блокируют: ${res.text}`);
});

test("d9: spec/rules.md как каталог — отказ, а не «файла нет»", (t) => {
  const { root, rules } = project(t);
  mkdirSync(rules);
  assertRefusal(check(root), "spec/rules.md");
});

test("d9: decisions.md изменения как каталог — отказ, а не «файла нет»", (t) => {
  const { root, decisions } = project(t);
  mkdirSync(decisions);
  assertRefusal(check(root), "decisions.md");
});

test("d9: висячая символическая ссылка на rules.md — отказ, а не «файла нет»", (t) => {
  const { root, rules } = project(t);
  symlinkSync(join(root, "spec", "missing-target.md"), rules);
  assertRefusal(check(root), "spec/rules.md");
});

test("d9: висячая символическая ссылка на decisions.md — отказ, а не «файла нет»", (t) => {
  const { root, decisions } = project(t);
  symlinkSync(join(root, "spec", "changes", TASK, "absent.md"), decisions);
  assertRefusal(check(root), "decisions.md");
});
