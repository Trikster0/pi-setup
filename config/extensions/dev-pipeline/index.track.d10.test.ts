// D-10 / UC-5.S6: у новой задачи с явным track (engineering и exploration, любой mode/risk)
// существующий `spec/rules.md` проверяется на формат даже тогда, когда готовой спецификации
// изменения ещё нет: нет каталога изменения, либо в exploration каталог пуст или содержит
// только черновые intent.md/decisions.md без UC-дельты.
// - испорченный или непроверяемый spec/rules.md блокирует pipeline_check и переход в done;
// - корректный либо отсутствующий spec/rules.md не блокирует из-за отсутствия спеки;
// - черновые файлы не обязаны быть валидной спекой и не должны создаваться;
// - legacy-состояние без track сохраняет прежний профиль (дельта по-прежнему требуется).
// Ожидания взяты из spec/changes/risk-based-dev-pipeline/{pipeline.md,decisions.md} и
// references/spec-format.md, не из реализации. Фейк — только граница pi: `exec` реально
// запускает command, поэтому исход решают настоящие spec_check.py и check_gates.py.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import factory from "./index.ts";

const STAMP = "2026-01-01T00:00:00.000Z";

// --- fake pi: the only external boundary faked, commands are really executed --------

const tools = new Map<string, any>();
let calls: Array<{ cmd: string; args: string[]; cwd?: string }> = [];

const pi = {
  registerTool(def: any) {
    tools.set(def.name, def);
  },
  on() {
    /* the tool_call guard is not exercised here */
  },
  async exec(cmd: string, args: string[], opts: any) {
    calls.push({ cmd, args, cwd: opts?.cwd });
    const run = spawnSync(cmd, args, { cwd: opts?.cwd, encoding: "utf8" });
    return { stdout: run.stdout ?? "", stderr: run.stderr ?? "", code: run.status ?? 1 };
  },
};

factory(pi as unknown as Parameters<typeof factory>[0]);

// spec-format.md: an R-block without **Требование** is not a checkable rule.
const INVALID_RULES = "## R-9 Правило без требования\n- **Проверка**: тест `r9`\n";
const VALID_RULES =
  "## R-1 Сохранность состояния\n" +
  "- **Требование**: чтение состояния не переписывает файл.\n" +
  "- **Проверка**: тест `r1`.\n" +
  "- **Источник**: change `d10`.\n";
// A draft, not a spec: intent.md sections are not filled in and no UC delta exists.
const DRAFT_INTENT = "# Черновик\n\nпока не формализовано\n";
// Draft decisions, not a spec: one well-formed D-block, no UC delta.
const DRAFT_DECISIONS =
  "# Решения\n\n## D-1 Ещё не формализовано\n- **Вопрос**: нужна ли UC-дельта?\n- **Ответ**: пока не решено.\n";

type Mode = "quick" | "standard" | "full";

interface Scenario {
  task: string;
  mode: Mode;
  track?: "engineering" | "exploration";
  stage?: "requirements" | "architecture" | "implementation" | "verification" | "done";
}

function scenario(t: { after: (fn: () => void) => void }, opts: Scenario) {
  const cwd = mkdtempSync(join(tmpdir(), "dp-d10-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const statePath = join(cwd, ".pi", "pipeline-state.json");
  mkdirSync(join(cwd, ".pi"), { recursive: true });
  writeFileSync(
    statePath,
    `${JSON.stringify(
      {
        version: 2,
        task: opts.task,
        mode: opts.mode,
        ...(opts.track === undefined ? {} : { track: opts.track }),
        stage: opts.stage ?? "verification",
        created_at: STAMP,
        updated_at: STAMP,
        approvals: { plan: null, spec: null },
      },
      null,
      2,
    )}\n`,
  );
  calls = [];
  const ctx: any = { cwd, hasUI: true, ui: { confirm: async () => true }, signal: undefined };
  const run = async (name: string, params: any = {}) => {
    const tool = tools.get(name);
    assert.ok(tool, `инструмент ${name} зарегистрирован`);
    return await tool.execute("call_test", params, undefined, undefined, ctx);
  };
  return {
    cwd,
    statePath,
    run,
    readState: () => JSON.parse(readFileSync(statePath, "utf8")),
    write: (rel: string, body: string) => {
      const path = join(cwd, rel);
      mkdirSync(join(path, ".."), { recursive: true });
      writeFileSync(path, body);
    },
  };
}

const text = (res: any): string =>
  Array.isArray(res.content)
    ? res.content.map((part: any) => part.text).join("\n")
    : String(res.content ?? "");

/** A green standard/full ledger from check_gates.py's documented contract. */
function greenLedger(h: ReturnType<typeof scenario>, task: string): void {
  const rows = [
    { ts: "2026-01-01T00:00:00Z", task, slice: 0, gate: "scope", cmd: "", exit: 0, actor: "worker", note: "applicable: tests" },
    { ts: "2026-01-01T00:01:00Z", task, slice: 1, gate: "tests", cmd: "pytest -q", exit: 0, passed: 2, failed: 0, actor: "worker" },
    { ts: "2026-01-01T00:02:00Z", task, slice: 1, gate: "tests", cmd: "pytest -q", exit: 0, passed: 2, failed: 0, actor: "lead" },
  ];
  writeFileSync(join(h.cwd, ".pi", "gates.jsonl"), `${rows.map((row) => JSON.stringify(row)).join("\n")}\n`);
}

// --- UC-5.S6: no change directory, rules still checked ---------------------------

test("uc5s6: engineering quick без каталога изменения и испорченным spec/rules.md → pipeline_check блокирует", async (t) => {
  const h = scenario(t, { task: "d10-eng-quick", mode: "quick", track: "engineering" });
  h.write("spec/rules.md", INVALID_RULES);

  const res = await h.run("pipeline_check");
  const output = text(res);
  assert.equal(res.isError, true, `испорченные правила без готовой спеки обязаны блокировать: ${output}`);
  assert.match(output, /spec\/rules\.md/, `диагностика называет проверяемый файл: ${output}`);
  assert.match(output, /R-9/, `диагностика называет нарушенное правило (реальный CLI): ${output}`);
});

test("uc5s6: engineering quick без каталога изменения и корректным spec/rules.md → проверка проходит, дельта не требуется", async (t) => {
  const h = scenario(t, { task: "d10-eng-ok", mode: "quick", track: "engineering" });
  h.write("spec/rules.md", VALID_RULES);

  const res = await h.run("pipeline_check");
  assert.notEqual(res.isError, true, `корректные правила и отсутствие спеки не блокируют: ${text(res)}`);
  assert.equal(
    existsSync(join(h.cwd, "spec", "changes", "d10-eng-ok")),
    false,
    "проверка не создаёт каталог изменения и не требует фиктивную дельту",
  );
});

test("uc5s6: engineering quick без каталога изменения и без spec/rules.md → отсутствие файла правил не блокирует", async (t) => {
  const h = scenario(t, { task: "d10-eng-none", mode: "quick", track: "engineering" });

  const res = await h.run("pipeline_check");
  assert.notEqual(res.isError, true, `нет файла правил и нет спеки — не блокирует: ${text(res)}`);
});

test("uc5s6: engineering standard — блокируют только испорченные правила, корректные проходят с тем же ledger", async (t) => {
  const broken = scenario(t, { task: "d10-eng-std", mode: "standard", track: "engineering" });
  greenLedger(broken, "d10-eng-std");
  broken.write("spec/rules.md", INVALID_RULES);
  const blocked = await broken.run("pipeline_check");
  assert.equal(blocked.isError, true, `при зелёных гейтах стандартного риска правила обязаны блокировать: ${text(blocked)}`);
  assert.match(text(blocked), /spec\/rules\.md/, `назван проверяемый файл: ${text(blocked)}`);

  const clean = scenario(t, { task: "d10-eng-std", mode: "standard", track: "engineering" });
  greenLedger(clean, "d10-eng-std");
  clean.write("spec/rules.md", VALID_RULES);
  const passed = await clean.run("pipeline_check");
  assert.notEqual(passed.isError, true, `контроль: корректные правила не блокируют: ${text(passed)}`);
});

test("uc5s6: путь spec/rules.md, который нельзя проверить (каталог), блокирует без каталога изменения", async (t) => {
  const h = scenario(t, { task: "d10-eng-dir", mode: "quick", track: "engineering" });
  mkdirSync(join(h.cwd, "spec", "rules.md"), { recursive: true });

  const res = await h.run("pipeline_check");
  const output = text(res);
  assert.equal(res.isError, true, `непроверяемый путь обязан блокировать: ${output}`);
  assert.match(output, /spec\/rules\.md/, `отказ называет путь: ${output}`);
});

// --- UC-5.S6: exploration drafts are not a ready spec ---------------------------

test("uc5s6: exploration full с пустым каталогом изменения и испорченными правилами → блокирует", async (t) => {
  const h = scenario(t, { task: "d10-exp-empty", mode: "full", track: "exploration" });
  greenLedger(h, "d10-exp-empty");
  mkdirSync(join(h.cwd, "spec", "changes", "d10-exp-empty"), { recursive: true });
  h.write("spec/rules.md", INVALID_RULES);

  const res = await h.run("pipeline_check");
  const output = text(res);
  assert.equal(res.isError, true, `пустой каталог изменения не отменяет проверку правил: ${output}`);
  assert.match(output, /R-9/, `диагностика называет нарушенное правило: ${output}`);
});

test("uc5s6: exploration full с черновым intent.md без UC-дельты — испорченные правила блокируют, корректные проходят", async (t) => {
  const broken = scenario(t, { task: "d10-exp-draft", mode: "full", track: "exploration" });
  greenLedger(broken, "d10-exp-draft");
  broken.write("spec/changes/d10-exp-draft/intent.md", DRAFT_INTENT);
  broken.write("spec/rules.md", INVALID_RULES);
  const blocked = await broken.run("pipeline_check");
  assert.equal(blocked.isError, true, `черновой intent.md не отменяет проверку правил: ${text(blocked)}`);
  assert.match(text(blocked), /spec\/rules\.md:1|spec\/rules\.md/, `назван файл правил: ${text(blocked)}`);

  const clean = scenario(t, { task: "d10-exp-draft", mode: "full", track: "exploration" });
  greenLedger(clean, "d10-exp-draft");
  clean.write("spec/changes/d10-exp-draft/intent.md", DRAFT_INTENT);
  clean.write("spec/rules.md", VALID_RULES);
  const passed = await clean.run("pipeline_check");
  assert.notEqual(
    passed.isError,
    true,
    `черновые intent/decisions не обязаны быть валидной спекой: ${text(passed)}`,
  );
});

test("uc5s6: exploration full с единственным черновым decisions.md без UC-дельты — испорченные правила блокируют, корректные проходят без фиктивной спеки", async (t) => {
  const broken = scenario(t, { task: "d10-exp-dec", mode: "full", track: "exploration" });
  greenLedger(broken, "d10-exp-dec");
  broken.write("spec/changes/d10-exp-dec/decisions.md", DRAFT_DECISIONS);
  broken.write("spec/rules.md", INVALID_RULES);
  const blocked = await broken.run("pipeline_check");
  const blockedText = text(blocked);
  assert.equal(blocked.isError, true, `черновой decisions.md не отменяет проверку правил: ${blockedText}`);
  assert.match(blockedText, /R-9/, `причина отказа — испорченное правило: ${blockedText}`);

  const clean = scenario(t, { task: "d10-exp-dec", mode: "full", track: "exploration" });
  greenLedger(clean, "d10-exp-dec");
  clean.write("spec/changes/d10-exp-dec/decisions.md", DRAFT_DECISIONS);
  clean.write("spec/rules.md", VALID_RULES);
  const passed = await clean.run("pipeline_check");
  assert.notEqual(
    passed.isError,
    true,
    `черновой decisions.md без UC-дельты не требует фиктивной intent.md или дельты: ${text(passed)}`,
  );
  assert.equal(
    existsSync(join(clean.cwd, "spec", "changes", "d10-exp-dec", "intent.md")),
    false,
    "проверка не создаёт фиктивную intent.md",
  );
});

// --- UC-5.S6: the transition to done is blocked the same way ---------------------

test("uc5s6: переход в done без готовой спеки блокируется испорченными правилами и проходит с корректными", async (t) => {
  const broken = scenario(t, { task: "d10-done", mode: "quick", track: "engineering" });
  broken.write("spec/rules.md", INVALID_RULES);
  const blocked = await broken.run("pipeline_state", { action: "advance" });
  assert.equal(blocked.isError, true, `в done нельзя при испорченных правилах: ${text(blocked)}`);
  assert.equal(broken.readState().stage, "verification", "стадия остаётся verification");

  const clean = scenario(t, { task: "d10-done", mode: "quick", track: "engineering" });
  clean.write("spec/rules.md", VALID_RULES);
  const passed = await clean.run("pipeline_state", { action: "advance" });
  assert.notEqual(passed.isError, true, `контроль: корректные правила пропускают в done: ${text(passed)}`);
  assert.equal(clean.readState().stage, "done", "стадия переведена в done");
});

// --- D-10: legacy state without track keeps the prior profile ---------------------

test("uc5s6: legacy-состояние без track по-прежнему требует спеку изменения (прежний профиль)", async (t) => {
  const h = scenario(t, { task: "legacy-task", mode: "standard" });
  const before = readFileSync(h.statePath, "utf8");

  const res = await h.run("pipeline_check");
  const output = text(res);
  assert.equal(res.isError, true, `legacy без track: отсутствие спеки по-прежнему блокирует: ${output}`);
  assert.match(output, /spec\/changes/, `отчёт называет отсутствующий каталог изменения: ${output}`);
  assert.equal(readFileSync(h.statePath, "utf8"), before, "проверка не переписывает состояние");
});
