// Regression tests for D-8 (UC-1.S7 / R-5, R-1) and D-9 (UC-5.S5) through the real
// extension surface: the `pipeline_state` / `pipeline_check` tools and the real
// spec_check.py CLI. Only the external pi boundary is faked; fs, core and index are real.
// Expected values come from spec/changes/risk-based-dev-pipeline/{pipeline.md,decisions.md},
// spec/rules.md R-1/R-5 and references/spec-format.md — never from the implementation.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import factory from "./index.ts";

const STAMP = "2026-01-01T00:00:00.000Z";
const SPEC_CHECK = fileURLToPath(
  new URL("../../skills/dev-pipeline/scripts/spec_check.py", import.meta.url),
);

// --- fake pi: the only external boundary faked ------------------------------

const tools = new Map<string, any>();
const execCalls: Array<{ cmd: string; args: string[]; opts: any }> = [];
let execResult = { stdout: "", stderr: "", code: 0 };

const pi = {
  registerTool(def: any) {
    tools.set(def.name, def);
  },
  on() {
    /* tool_call guard is not exercised here */
  },
  async exec(cmd: string, args: string[], opts: any) {
    execCalls.push({ cmd, args, opts });
    return execResult;
  },
};

factory(pi as unknown as Parameters<typeof factory>[0]);

function setup() {
  const cwd = mkdtempSync(join(tmpdir(), "dp-d8-idx-"));
  const statePath = join(cwd, ".pi", "pipeline-state.json");
  const ctx: any = { cwd, hasUI: true, ui: { confirm: async () => true }, signal: undefined };
  execCalls.length = 0;
  execResult = { stdout: "", stderr: "", code: 0 };
  const run = async (params: any) => {
    const tool = tools.get("pipeline_state");
    assert.ok(tool, "инструмент pipeline_state зарегистрирован");
    return await tool.execute("call_test", params, undefined, undefined, ctx);
  };
  const runNamed = async (name: string, params: any) => {
    const tool = tools.get(name);
    assert.ok(tool, `инструмент ${name} зарегистрирован`);
    return await tool.execute("call_test", params, undefined, undefined, ctx);
  };
  return {
    cwd,
    statePath,
    run,
    runNamed,
    execCalls,
    readState: () => JSON.parse(readFileSync(statePath, "utf8")),
    writeLegacy: (over: Record<string, unknown> = {}) => {
      mkdirSync(join(cwd, ".pi"), { recursive: true });
      writeFileSync(
        statePath,
        `${JSON.stringify(
          {
            version: 2,
            task: "legacy-task",
            mode: "standard",
            stage: "architecture",
            created_at: STAMP,
            updated_at: STAMP,
            approvals: { plan: STAMP, spec: STAMP },
            ...over,
          },
          null,
          2,
        )}\n`,
      );
    },
  };
}

const text = (res: any): string =>
  (Array.isArray(res.content) ? res.content.map((c: any) => c.text).join("\n") : String(res.content)) ?? "";

/** spec_check.py invocations captured from the fake pi.exec. */
const specCalls = (calls: Array<{ cmd: string; args: string[] }>) =>
  calls.filter((call) => call.args[0] === SPEC_CHECK);

// --- UC-1.S7: a new task needs an explicit track ----------------------------

test("uc1s7: pipeline_state init без track отказывает и не создаёт файл состояния", async () => {
  const h = setup();
  const res = await h.run({ action: "init", task: "new-task", mode: "quick" });
  assert.equal(res.isError, true, `init без track должен отказывать: ${text(res)}`);
  assert.ok(text(res).length > 0, "отказ обязан объяснить причину");
  assert.equal(existsSync(h.statePath), false, `файл состояния не должен появиться: ${h.statePath}`);
});

test("uc1s7: pipeline_state init с track сохраняет зрелость (контроль)", async () => {
  const h = setup();
  const res = await h.run({ action: "init", task: "new-task", mode: "quick", track: "exploration" });
  assert.ok(!res.isError, `init с track должен проходить: ${text(res)}`);
  assert.equal(h.readState().track, "exploration", "зрелость записана в состояние");
  assert.equal(h.readState().mode, "quick", "риск и зрелость независимы");
});

test("uc1s7: pipeline_state switch на новую задачу без track отказывает без изменения активного файла", async () => {
  const h = setup();
  const started = await h.run({ action: "init", task: "active-task", mode: "quick", track: "engineering" });
  assert.ok(!started.isError, `подготовка: активная задача с track: ${text(started)}`);
  const before = readFileSync(h.statePath, "utf8");

  const res = await h.run({ action: "switch", task: "brand-new-task", mode: "quick" });
  assert.equal(res.isError, true, `switch на новую задачу без track должен отказывать: ${text(res)}`);
  assert.equal(readFileSync(h.statePath, "utf8"), before, "активное состояние не изменено");
});

// --- UC-1.S3 / R-1: legacy v2 state stays readable and restorable -----------

test("uc1s3: legacy state v2 без track читается, и advance сохраняет прежние approvals", async () => {
  const h = setup();
  h.writeLegacy();
  const before = readFileSync(h.statePath, "utf8");

  const shown = await h.run({ action: "show" });
  assert.ok(!shown.isError, `legacy-состояние должно читаться: ${text(shown)}`);
  assert.equal(shown.details.state.task, "legacy-task", "задача показана без требования track");
  assert.equal(readFileSync(h.statePath, "utf8"), before, "чтение не переписывает файл состояния");

  const advanced = await h.run({ action: "advance" });
  assert.ok(!advanced.isError, `переход по прежним правилам должен работать: ${text(advanced)}`);
  assert.equal(h.readState().stage, "implementation", "стадия переведена по таблице переходов");
  assert.deepEqual(
    h.readState().approvals,
    { plan: STAMP, spec: STAMP },
    "прежние подтверждения не сброшены и не переписаны",
  );
});

// --- UC-5.S5 / D-9: existing project files are validated for a new track ----

test("uc5s5: pipeline_check с явным track требует проверки имеющихся spec/rules.md и decisions.md", async () => {
  const h = setup();
  const started = await h.run({ action: "init", task: "d9-task", mode: "standard", track: "engineering" });
  assert.ok(!started.isError, `подготовка: задача с track: ${text(started)}`);

  // The change delta exists, so spec_check runs at all (UC-5.S4); the project files are
  // the ones under validation, and both are deliberately broken by spec-format.md rules.
  writeFileSync(
    join(mkdir(join(h.cwd, "spec", "changes", "d9-task")), "intent.md"),
    "## Зачем\n\nпроверка\n\n## Решение\n\nдельта\n\n## Отвергнутые варианты\n\nнет\n\n## Границы\n\nнет\n\n## Открытые вопросы\n\nнет\n",
  );
  writeFileSync(
    join(h.cwd, "spec", "changes", "d9-task", "billing.md"),
    "## ADDED UC-1 Проба\n- **Критичность**: major\n- **Актор**: разработчик\n- **Цель**: результат\n- **Гарантия успеха**: результат виден\n- **Минимальная гарантия**: ошибка видна\n- **Автотесты**: нет\n### Сценарии\n- UC-1.S1 условие → результат\n",
  );
  // No **Требование** line: violates the R-block grammar of references/spec-format.md.
  writeFileSync(
    join(h.cwd, "spec", "rules.md"),
    "## R-9 Правило без требования\n- **Проверка**: тест `r9`\n",
  );
  // No **Ответ** line: violates the D-block grammar; written to both places the contract
  // can mean by "decisions.md изменения", so the test does not depend on that reading.
  writeFileSync(
    join(h.cwd, "spec", "decisions.md"),
    "## D-1 Вопрос без ответа\n- **Вопрос**: что делать?\n- **Почему**: молчание опасно.\n",
  );
  writeFileSync(
    join(h.cwd, "spec", "changes", "d9-task", "decisions.md"),
    "## D-1 Вопрос без ответа\n- **Вопрос**: что делать?\n- **Почему**: молчание опасно.\n",
  );

  const res = await h.runNamed("pipeline_check", {});
  assert.equal(res.details.specExit, 0, `проверка спецификации выполнена внутри инструмента: ${text(res)}`);
  const calls = specCalls(h.execCalls);
  assert.equal(calls.length, 1, `spec_check.py должен запускаться один раз: ${JSON.stringify(h.execCalls)}`);
  assert.ok(
    calls[0].args.includes("--check-existing-project-files"),
    `spec_check.py для явного track обязан получить opt-in проверку: ${JSON.stringify(calls[0].args)}`,
  );

  // Independent oracle for the flag's meaning: the real CLI, same argv, same project.
  const real = spawnSync("python3", calls[0].args, { cwd: h.cwd, encoding: "utf8" });
  const output = `${real.stdout ?? ""}${real.stderr ?? ""}`;
  assert.notEqual(real.status, 0, `испорченные spec/rules.md и decisions.md должны блокировать: ${output}`);
  assert.doesNotMatch(output, /unrecognized arguments/, `флаг не должен отвергаться парсером: ${output}`);
  assert.match(output, /R-9/, `отчёт обязан назвать нарушенное правило R-9: ${output}`);
  assert.match(output, /D-1/, `отчёт обязан назвать нарушенное решение D-1: ${output}`);
});

test("uc5s5: pipeline_check для legacy state без track не передаёт новый признак", async () => {
  const h = setup();
  h.writeLegacy();
  mkdir(join(h.cwd, "spec", "changes", "legacy-task"));
  writeFileSync(join(h.cwd, "spec", "rules.md"), "## R-9 Правило без требования\n- **Проверка**: тест `r9`\n");

  await h.runNamed("pipeline_check", {});
  const calls = specCalls(h.execCalls);
  assert.equal(calls.length, 1, `spec_check.py должен запускаться один раз: ${JSON.stringify(h.execCalls)}`);
  assert.ok(
    !calls[0].args.includes("--check-existing-project-files"),
    `старое поведение spec_check сохраняется без нового признака: ${JSON.stringify(calls[0].args)}`,
  );
  assert.ok(calls[0].args.includes("--mode"), "прежние аргументы spec_check не потеряны");
  assert.equal(
    calls[0].args[calls[0].args.indexOf("--mode") + 1],
    "standard",
    "режим берётся из сохранённого состояния",
  );
});

// Local helper: mkdir -p that returns its path, keeping the fixtures above readable.
function mkdir(path: string): string {
  mkdirSync(path, { recursive: true });
  return path;
}
