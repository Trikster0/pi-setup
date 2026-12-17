// Integration tests for the real factory (T2, T3-integration, T4-integration, T7, T9, T11, T12, T13, T14, T15–T22, T30, T31).
// The pipeline works on the declarative use-case spec: no slice stage, approvals are plan+spec.
// Only the external pi boundary is faked; fs, core and index are real.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  statSync,
  symlinkSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import factory from "./index.ts";

// --- fake pi: the only external boundary faked (D2) ------------------------

const tools = new Map<string, any>();
const hooks = new Map<string, Function[]>();
const execCalls: Array<{ cmd: string; args: string[]; opts: any }> = [];
let execResult = { stdout: "", stderr: "", code: 0 };
// T7: programable exec failure — the R5 scenario where pi.exec itself throws.
let execError: Error | null = null;

// Active tool set as the host sees it: the manual-activation hook mutates this at runtime.
let activeTools: string[] = ["read"];

const pi = {
  registerTool(def: any) {
    tools.set(def.name, def);
  },
  getActiveTools: () => [...activeTools],
  setActiveTools(names: string[]) {
    activeTools = [...names];
  },
  on(event: string, handler: Function) {
    const list = hooks.get(event) ?? [];
    list.push(handler);
    hooks.set(event, list);
  },
  exec: async (cmd: string, args: string[], opts: any) => {
    execCalls.push({ cmd, args, opts });
    if (execError) throw execError;
    return execResult;
  },
};

// The pi host calls the factory exactly once per module — mirror that here.
// ponytail: the stub implements only the three members this extension uses; the cast keeps
// the test double honest instead of stubbing 30 unused ExtensionAPI members.
factory(pi as unknown as Parameters<typeof factory>[0]);

// Script paths per D8: resolved from this file with the same relative URL the
// extension uses — an independent oracle for <scripts>/run_gate.py / check_gates.py.
const RUN_GATE = fileURLToPath(
  new URL("../../skills/dev-pipeline/scripts/run_gate.py", import.meta.url),
);
const CHECK_GATES = fileURLToPath(
  new URL("../../skills/dev-pipeline/scripts/check_gates.py", import.meta.url),
);

function setup(opts: { hasUI?: boolean; confirm?: boolean } = {}) {
  const cwd = mkdtempSync(join(tmpdir(), "dp-idx-"));
  const statePath = join(cwd, ".pi", "pipeline-state.json");
  const ctx: any = {
    cwd,
    hasUI: opts.hasUI ?? true,
    ui: { confirm: async () => opts.confirm ?? true },
    signal: undefined,
  };
  execCalls.length = 0;
  execResult = { stdout: "", stderr: "", code: 0 };
  execError = null;
  const run = async (params: any) => {
    const tool = tools.get("pipeline_state");
    assert.ok(tool, "инструмент pipeline_state зарегистрирован");
    return await tool.execute("call_test", params, undefined, undefined, ctx);
  };
  // Generic seam for the S2 tools (T7/T11): same fake-pi harness, any tool name.
  const runNamed = async (name: string, params: any) => {
    const tool = tools.get(name);
    assert.ok(tool, `инструмент ${name} зарегистрирован`);
    return await tool.execute("call_test", params, undefined, undefined, ctx);
  };
  const readState = () => JSON.parse(readFileSync(statePath, "utf8"));
  return {
    cwd,
    statePath,
    ctx,
    run,
    runNamed,
    readState,
    setExec: (r: any) => {
      execResult = r;
    },
    setExecError: (e: Error | null) => {
      execError = e;
    },
  };
}

function assertContentDetails(res: any, label: string) {
  assert.ok(res, `${label}: результат не пустой`);
  assert.ok("content" in res, `${label}: результат имеет content`);
  assert.ok("details" in res, `${label}: результат имеет details`);
  const nonEmpty = Array.isArray(res.content)
    ? res.content.length > 0
    : typeof res.content === "string" && res.content.length > 0;
  assert.ok(nonEmpty, `${label}: content непустой (объяснение/данные)`);
  assert.ok(
    res.details && typeof res.details === "object",
    `${label}: details — объект`,
  );
}

// Collect every string literal (const/enum) from an action schema node.
function collectStringLiterals(node: any, out = new Set<string>()): Set<string> {
  if (!node || typeof node !== "object") return out;
  if (Array.isArray(node)) {
    for (const item of node) collectStringLiterals(item, out);
    return out;
  }
  if (typeof node.const === "string") out.add(node.const);
  if (Array.isArray(node.enum)) {
    for (const v of node.enum) if (typeof v === "string") out.add(v);
  }
  for (const v of Object.values(node)) collectStringLiterals(v, out);
  return out;
}

// --- T2: real state file on disk -------------------------------------------

test("T2: pipeline_state init создаёт <tmp>/.pi/pipeline-state.json по схеме R1", async () => {
  const h = setup();
  const res = await h.run({ action: "init", task: "it-task", mode: "standard", track: "engineering" });
  assert.ok(!res.isError, `init не должен отказывать: ${JSON.stringify(res.content)}`);
  assertContentDetails(res, "init");
  assert.ok(existsSync(h.statePath), `файл создан: ${h.statePath}`);
  const st = h.readState();
  assert.deepEqual(st, {
    version: 2,
    task: "it-task",
    mode: "standard",
    track: "engineering",
    stage: "requirements",
    created_at: st.created_at,
    updated_at: st.updated_at,
    approvals: { plan: null, spec: null },
  });
  assert.ok(!Number.isNaN(Date.parse(st.created_at)), "created_at — timestamp");
  assert.ok(!Number.isNaN(Date.parse(st.updated_at)), "updated_at — timestamp");
});

// --- T3 integration: five actions through execute ---------------------------

test("T3: show возвращает состояние и не изменяет файл", async () => {
  const h = setup();
  await h.run({ action: "init", task: "show-task", mode: "quick", track: "engineering" });
  const before = readFileSync(h.statePath, "utf8");
  const mtime = statSync(h.statePath).mtimeMs;
  const res = await h.run({ action: "show" });
  assert.ok(!res.isError, `show не должен отказывать: ${JSON.stringify(res.content)}`);
  assertContentDetails(res, "show");
  assert.deepEqual(res.details.state, { ...JSON.parse(before), track: "engineering" }, "details.state — текущее состояние с инженерной зрелостью для legacy");
  assert.equal(readFileSync(h.statePath, "utf8"), before, "содержимое файла не изменилось");
  assert.equal(statSync(h.statePath).mtimeMs, mtime, "mtime файла не изменился");
});

test("T3: advance переводит стадию вперёд через execute", async () => {
  const h = setup();
  await h.run({ action: "init", task: "adv-task", mode: "quick", track: "engineering" });
  const res = await h.run({ action: "advance" });
  assert.ok(!res.isError, `свободный переход: ${JSON.stringify(res.content)}`);
  assert.equal(h.readState().stage, "architecture");
});

test("T3: advance к done исполняет проверку gates через pi.exec", async () => {
  const h = setup();
  await h.run({ action: "init", task: "done-task", mode: "quick", track: "engineering" });
  // requirements→architecture→implementation→verification (free in quick)
  for (let i = 0; i < 3; i++) {
    const r = await h.run({ action: "advance" });
    assert.ok(!r.isError, `переход ${i + 1} должен быть свободным: ${JSON.stringify(r.content)}`);
  }
  assert.equal(h.readState().stage, "verification");
  h.setExec({ stdout: "all gates green", stderr: "", code: 0 });
  const before = execCalls.length;
  const res = await h.run({ action: "advance" });
  assert.ok(!res.isError, `done при gatesExit 0: ${JSON.stringify(res.content)}`);
  assert.ok(execCalls.length > before, "выполнен вызов pi.exec (check_gates)");
  assert.equal(h.readState().stage, "done");
});

// --- T4 integration: request_approval ---------------------------------------

const PLAN = "Сначала проверим миграцию.\n\nЗатем прогоним тесты.\nПоследняя строка: не менять базу v1.";
const PLAN_B = PLAN.replace("не менять базу v1.", "проверить миграцию v1.");

test("plan review: missing, unsafe and oversized text never opens UI or changes state", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "show-plan", mode: "standard", track: "engineering" });
  let calls = 0;
  h.ctx.ui.confirm = async () => { calls++; return true; };
  const initial = readFileSync(h.statePath);
  for (const kind of ["plan", "plan_and_spec"]) {
    for (const plan of [undefined, "", " \n ", "one\u001B[2J", "one\u009B2J", "two\u202E", "\u034F",
      "x".repeat(4001), "x\n".repeat(40) + "last", null, []]) {
      const result = await h.run({ action: "request_approval", kind, plan });
      assert.equal(result.isError, true, JSON.stringify(plan));
      assert.match(resultText(result), /план|plan/i);
    }
  }
  assert.equal(calls, 0);
  assert.deepEqual(readFileSync(h.statePath), initial);
});

test("plan review: changing only the last line revokes prior approval; spec and scenario SHA are untouched", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "versioned-plan", mode: "standard", track: "engineering" });
  await h.run({ action: "advance" });
  assert.equal((await h.run({ action: "request_approval", kind: "spec" })).isError, undefined);
  const approved = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.ok(!approved.isError, resultText(approved));
  const previous = { ...h.readState(), scenarioApproval: "a".repeat(64) };
  writeFileSync(h.statePath, JSON.stringify(previous));
  h.ctx.ui.confirm = async (_title: string, message: string) => {
    assert.ok(message.endsWith(PLAN_B), "reviewer receives last line, not previous text");
    assert.equal(h.readState().approvals.plan, null, "pending plan has no inherited timestamp");
    return false;
  };
  const denied = await h.run({ action: "request_approval", kind: "plan", plan: PLAN_B });
  assert.ok(denied.isError);
  assert.match(resultText(denied), /не получено/);
  assert.equal(h.readState().approvals.plan, null);
  assert.equal(h.readState().approvals.spec, previous.approvals.spec);
  assert.equal(h.readState().scenarioApproval, previous.scenarioApproval);
  assert.ok((await h.run({ action: "advance" })).isError);
  h.ctx.ui.confirm = async () => true;
  const accepted = await h.run({ action: "request_approval", kind: "plan", plan: PLAN_B });
  assert.ok(!accepted.isError, resultText(accepted));
  assert.equal(h.readState().planReview.sha256, createHash("sha256").update(PLAN_B).digest("hex"));
  assert.ok(!(await h.run({ action: "advance" })).isError);
  const implementing = readFileSync(h.statePath);
  h.ctx.ui.confirm = async () => assert.fail("no plan dialogue after architecture");
  const tooLate = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.ok(tooLate.isError);
  assert.match(resultText(tooLate), /implementation|architecture/);
  assert.deepEqual(readFileSync(h.statePath), implementing);
});

test("plan review: A → B → A rejects old confirmations, even when the exact text comes back", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "parallel-plan", mode: "full", track: "engineering" });
  const dialogs: Array<(answer: boolean) => void> = [];
  let entered!: () => void;
  h.ctx.ui.confirm = () => new Promise<boolean>((resolve) => {
    dialogs.push(resolve);
    entered();
  });
  const open = async (plan: string) => {
    const ready = new Promise<void>((resolve) => { entered = resolve; });
    const result = h.run({ action: "request_approval", kind: "plan", plan });
    await Promise.race([ready, result.then((r: any) => assert.fail(resultText(r)))]);
    return { result };
  };
  const first = await open(PLAN);
  const middle = await open(PLAN_B);
  const last = await open(PLAN);
  dialogs[0](true);
  dialogs[1](true);
  for (const request of [first, middle]) {
    const verdict = await request.result;
    assert.ok(verdict.isError);
    assert.match(resultText(verdict), /план/);
  }
  assert.equal(h.readState().approvals.plan, null);
  dialogs[2](true);
  assert.ok(!(await last.result).isError);
  assert.equal(h.readState().planReview.sha256, createHash("sha256").update(PLAN).digest("hex"));
  assert.equal(typeof h.readState().approvals.plan, "string");
});

test("plan review: confirmation cannot apply after stored digest or stage changes", async (t) => {
  for (const update of [
    (s: any) => { s.planReview = { ...s.planReview, sha256: "f".repeat(64) }; },
    (s: any) => { s.stage = "architecture"; },
  ]) {
    const h = setup();
    t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
    await h.run({ action: "init", task: "mutated-plan", mode: "full", track: "engineering" });
    h.ctx.ui.confirm = async () => {
      const state = h.readState();
      update(state);
      writeFileSync(h.statePath, JSON.stringify(state));
      return true;
    };
    const refused = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
    assert.ok(refused.isError);
    assert.equal(h.readState().approvals.plan, null);
  }
});

test("T4: request_approval подтверждается через ui.confirm и пишет timestamp", async () => {
  const h = setup({ hasUI: true, confirm: true });
  await h.run({ action: "init", task: "appr-task", mode: "standard", track: "engineering" });
  let displayed = "";
  h.ctx.ui.confirm = async (_title: string, message: string) => {
    displayed = message;
    assert.equal(h.readState().approvals.plan, null);
    assert.equal(h.readState().version, 3, "старый контроллер не может одобрить ожидающий план");
    return true;
  };
  const res = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.ok(!res.isError, `подтверждение: ${JSON.stringify(res.content)}`);
  assert.ok(displayed.endsWith(PLAN));
  assert.equal(h.readState().planReview.sha256, createHash("sha256").update(PLAN).digest("hex"));
  assertContentDetails(res, "request_approval");
  const st = h.readState();
  assert.equal(typeof st.approvals.plan, "string");
  assert.ok(!Number.isNaN(Date.parse(st.approvals.plan)), "plan — валидный timestamp");
  assert.equal(st.approvals.spec, null, "spec не затронут");
});

for (const mode of ["standard", "full"] as const) {
  test(`одно подтверждение плана и спеки открывает implementation (${mode})`, async (t) => {
    const h = setup({ hasUI: true });
    t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
    let confirmations = 0;
    h.ctx.ui.confirm = async () => {
      confirmations++;
      return true;
    };
    // Legacy v2 без track: подтверждение пары plan+spec — контракт прежних
    // состояний (engineering в standard/full требует только plan, D-8/R-5).
    writeLegacyState(h, { task: "combined", mode, stage: "requirements" });
    await h.run({ action: "advance" });
    const approval = await h.run({ action: "request_approval", kind: "plan_and_spec", plan: PLAN });
    assert.ok(!approval.isError, resultText(approval));
    assert.equal(confirmations, 1);
    const { plan, spec } = h.readState().approvals;
    assert.ok(!Number.isNaN(Date.parse(plan)));
    assert.equal(spec, plan);
    const advance = await h.run({ action: "advance" });
    assert.ok(!advance.isError, resultText(advance));
    assert.equal(h.readState().stage, "implementation");
  });
}

test("T4: отклонение ui.confirm → оба approval не записаны", async () => {
  const h = setup({ hasUI: true, confirm: false });
  await h.run({ action: "init", task: "appr-task", mode: "standard", track: "engineering" });
  const res = await h.run({ action: "request_approval", kind: "plan_and_spec", plan: PLAN });
  assert.ok(res.isError);
  assert.match(resultText(res), /не получено/);
  assert.deepEqual(h.readState().approvals, { plan: null, spec: null });
});

test("T4: без UI → isError с объяснением, approval не записан", async () => {
  const h = setup({ hasUI: false, confirm: true });
  await h.run({ action: "init", task: "appr-task", mode: "standard", track: "engineering" });
  const res = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.equal(res.isError, true, "отказ при !hasUI — isError");
  assertContentDetails(res, "request_approval (!hasUI)");
  assert.equal(h.readState().approvals.plan, null, "approval не установлен");
});

test("T4: схема параметров содержит switch и не даёт прямой установки approvals", () => {
  const tool = tools.get("pipeline_state");
  assert.ok(tool, "инструмент pipeline_state зарегистрирован");
  const actionValues = collectStringLiterals(tool.parameters?.properties?.action);
  assert.deepEqual(
    [...actionValues].sort(),
    ["advance", "init", "request_approval", "show", "switch"],
    "прямой установки approvals среди действий нет",
  );
});

test("switch resumes the previous state and refuses a concurrent lock", async () => {
  const h = setup();
  await h.run({ action: "init", task: "first", mode: "standard", track: "engineering" });
  await h.run({ action: "request_approval", kind: "plan_and_spec", plan: PLAN });
  await h.run({ action: "advance" });
  const original = h.readState();
  assert.ok(!(await h.run({ action: "switch", task: "second", mode: "full", track: "engineering" })).isError);
  assert.equal(h.readState().task, "second");
  assert.deepEqual(h.readState().approvals, { plan: null, spec: null });
  mkdirSync(`${h.statePath}.lock`);
  assert.equal((await h.run({ action: "switch", task: "first" })).isError, true);
  assert.equal(h.readState().task, "second");
  rmSync(`${h.statePath}.lock`, { recursive: true });
  assert.ok(!(await h.run({ action: "switch", task: "first" })).isError);
  assert.deepEqual(h.readState(), original);
});

test("a running gate prevents switching across controller calls", async () => {
  const h = setup();
  await h.run({ action: "init", task: "first", mode: "quick", track: "engineering" });
  const previous = pi.exec;
  let started!: () => void;
  let finish!: (value: typeof execResult) => void;
  const running = new Promise<void>((resolve) => { started = resolve; });
  pi.exec = async () => { started(); return await new Promise((resolve) => { finish = resolve; }); };
  try {
    const gate = h.runNamed("pipeline_gate", { gate: "tests", actor: "lead", command: ["true"] });
    await running;
    assert.equal(
      (await h.run({ action: "switch", task: "second", mode: "quick", track: "engineering" })).isError,
      true,
    );
    assert.equal(h.readState().task, "first");
    finish({ stdout: "", stderr: "", code: 0 });
    assert.ok(!(await gate).isError);
    assert.ok(
      !(await h.run({ action: "switch", task: "second", mode: "quick", track: "engineering" })).isError,
    );
  } finally { pi.exec = previous; }
});

// --- T12: factory registration shape ----------------------------------------

test("T12: фабрика регистрирует инструменты контроллера; результаты content+details", async () => {
  assert.deepEqual(
    [...tools.keys()],
    ["pipeline_state", "pipeline_gate", "pipeline_check", "validate_spec", "list_scenarios",
      "get_scenario", "generate_scenario_test", "run_scenario", "get_scenario_trace", "analyze_impact",
      "check_spec_drift", "get_scenario_code", "generate_regression_test", "verify_acceptance", "freeze_scenarios",
      "generate_api_client", "check_api_client"],
    "набор инструментов",
  );
  const h = setup();
  const initRes = await h.run({ action: "init", task: "t12-task", mode: "quick", track: "engineering" });
  assertContentDetails(initRes, "init");
  const showRes = await h.run({ action: "show" });
  assertContentDetails(showRes, "show");
});

// --- T14: check_gates.py argv in verification (regression: ledger is positional) -

// Oracle: the real check_gates.py (its argparse CLI contract), not a pi.exec mock:
// the --ledger flag does not exist in the script; ledger is a positional argument.
test("T14: advance в verification → реальный check_gates.py принимает argv (ledger позиционный, без --ledger)", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "t14-argv", mode: "standard", track: "engineering" });
  await h.run({ action: "request_approval", kind: "plan_and_spec", plan: PLAN });
  // requirements → architecture → (plan) → implementation → verification
  for (let i = 0; i < 3; i++) {
    const r = await h.run({ action: "advance" });
    assert.ok(!r.isError, `переход ${i + 1} должен быть свободным: ${JSON.stringify(r.content)}`);
  }
  assert.equal(h.readState().stage, "verification");

  // Minimal valid standard ledger (line format from the run_gate/check_gates contract).
  const ledgerPath = join(h.cwd, ".pi", "gates.jsonl");
  writeFileSync(
    ledgerPath,
    [
      { ts: "2026-01-01T00:00:00Z", task: "t14-argv", slice: 0, gate: "scope", cmd: "", exit: 0, actor: "worker", note: "applicable: tests" },
      { ts: "2026-01-01T00:00:01Z", task: "t14-argv", slice: 1, gate: "tests", cmd: "node --test", exit: 0, passed: 1, failed: 0, actor: "worker" },
      { ts: "2026-01-01T00:00:02Z", task: "t14-argv", slice: 1, gate: "tests", cmd: "node --test", exit: 0, passed: 1, actor: "lead" },
    ].map((line) => `${JSON.stringify(line)}\n`).join(""),
  );

  await h.run({ action: "advance" });
  const call = execCalls.find((c) => c.args.some((a) => a.endsWith("check_gates.py")));
  assert.ok(call, `pi.exec вызван с check_gates.py: ${JSON.stringify(execCalls)}`);
  assert.equal(call.cmd, "python3", "check_gates.py исполняется через python3");

  // (b) Most reliable oracle: run the received argv through the real python3/script.
  const real = spawnSync(call.cmd, call.args, { cwd: h.cwd, encoding: "utf8" });
  assert.notEqual(
    real.status,
    2,
    `реальный check_gates.py отверг argv (exit ${real.status}): ${real.stderr}`,
  );
  assert.ok(
    !real.stderr.includes("unrecognized arguments"),
    `argv не прошёл argparse: ${real.stderr}`,
  );

  // (a) argv shape against the CLI contract.
  assert.ok(!call.args.includes("--ledger"), `флаг --ledger отсутствует: ${JSON.stringify(call.args)}`);
  const li = call.args.indexOf(ledgerPath);
  assert.ok(li > 0, `ledgerPath в argv: ${JSON.stringify(call.args)}`);
  assert.ok(
    !call.args[li - 1].startsWith("-"),
    `ledger — позиционный элемент, а не значение флага: prev=${call.args[li - 1]}`,
  );
  const flagValue = (flag: string): string => {
    const i = call.args.indexOf(flag);
    assert.ok(i >= 0, `argv содержит ${flag}: ${JSON.stringify(call.args)}`);
    return call.args[i + 1];
  };
  assert.equal(flagValue("--mode"), "standard", "--mode из state");
  assert.equal(flagValue("--task"), "t14-argv", "--task из state");
  assert.ok(flagValue("--reviews"), "--reviews задан");
});

// --- T15 integration: damaged state file through the tool seam (M1 fail-closed) -

test("T15: init поверх повреждённого state-файла через execute → не success, файл цел", async () => {
  const h = setup();
  await h.run({ action: "init", task: "t15-task", mode: "quick", track: "engineering" });
  // Valid JSON of the wrong shape (unknown version, stage done): on the unfixed code
  // init treats it as a finished task and overwrites it — silent state loss.
  const damaged =
    `${JSON.stringify(
      {
        version: 3,
        task: "damaged-task",
        mode: "quick",
        stage: "done",
        created_at: "2026-11-19T10:00:00Z",
        updated_at: "2026-11-19T10:00:00Z",
        approvals: { plan: null, spec: null },
      },
      null,
      2,
    )}\n`;
  writeFileSync(h.statePath, damaged);
  const outcome = await h
    .run({ action: "init", task: "replacement-task", mode: "full", track: "engineering" })
    .then((r: any) => (r && !r.isError ? "ok" : "refused"), () => "blocked");
  assert.notEqual(outcome, "ok", "init над повреждённым файлом не должен рапортовать успех (fail-closed)");
  assert.equal(readFileSync(h.statePath, "utf8"), damaged, "повреждённый файл не перезаписан");
});

// --- T20 integration: approvals-shape fail-closed through the tool seam (M1b) --

// R1/D4: a state file whose approvals object lacks plan/spec is a damaged file.
// On the unfixed code loadState accepts it and the architecture→implementation gate passes
// with no plan recorded — the exact fail-open M1b closes.
test("T20: файл с approvals {} → execute отказывает, файл не деградирует", async () => {
  const h = setup();
  await h.run({ action: "init", task: "t20-task", mode: "standard", track: "engineering" });
  const damaged = { ...h.readState(), stage: "architecture", approvals: {} };
  writeFileSync(h.statePath, `${JSON.stringify(damaged, null, 2)}\n`);
  const bytes = readFileSync(h.statePath, "utf8");

  // init поверх такого файла не должен рапортовать успех/перезапись.
  const initOutcome = await h
    .run({ action: "init", task: "t20-other", mode: "full", track: "engineering" })
    .then((r: any) => (r && !r.isError ? "ok" : "refused"), () => "blocked");
  assert.notEqual(initOutcome, "ok", "init над файлом с approvals {} не должен рапортовать успех");
  assert.equal(readFileSync(h.statePath, "utf8"), bytes, "файл после init не деградировал");

  // Главное: advance в implementation без plan обязан отказывать fail-closed.
  const advanceOutcome = await h
    .run({ action: "advance" })
    .then((r: any) => (r && !r.isError ? "ok" : "refused"), () => "blocked");
  assert.notEqual(
    advanceOutcome,
    "ok",
    "architecture→implementation при approvals {} должен быть запрещён: отсутствующий plan — это не подтверждение",
  );
  assert.equal(
    readFileSync(h.statePath, "utf8"),
    bytes,
    "файл не деградировал: стадия не сдвинулась, повреждённая форма approvals не перезаписана",
  );
});

// --- T16: confirm is bound to the task shown in the dialog (M2 TOCTOU) ---------

test("T16: смена state во время confirm → отказ, approval не пишется на чужую задачу", async () => {
  const h = setup();
  await h.run({ action: "init", task: "task-a", mode: "full", track: "engineering" });
  // requirements → architecture (the free transition before the approval gate).
  await h.run({ action: "advance" });
  assert.equal(h.readState().stage, "architecture", "задача A доведена до architecture");
  let dialogMessage = "";
  h.ctx.ui.confirm = async (_title: string, message: string) => {
    dialogMessage = message;
    // A parallel init replaces the file while the dialog is open: another task,
    // approvals reset — the exact M2 sequence.
    writeFileSync(
      h.statePath,
      `${JSON.stringify(
        {
          version: 2,
          task: "task-b",
          mode: "standard",
          stage: "requirements",
          created_at: "2026-11-19T11:00:00Z",
          updated_at: "2026-11-19T11:00:00Z",
          approvals: { plan: null, spec: null },
        },
        null,
        2,
      )}\n`,
    );
    return true;
  };
  const res = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.ok(dialogMessage.includes("task-a"), `диалог показан по state задачи A: ${dialogMessage}`);
  const latest = h.readState();
  assert.equal(latest.approvals.plan, null, "approval не пишется на чужую задачу B");
  assert.equal(res.isError, true, "отказ: latest.task (task-b) ≠ задача диалога (task-a)");
  assertContentDetails(res, "request_approval (state changed during confirm)");
});

// --- T21: confirm is bound to the state GENERATION, not just the task name (M2b) -

// Re-init of the SAME task name produces a new generation: new created_at, approvals
// reset. The dialog was shown for the old generation, so the approval must not land on
// the new one — task name equality alone is not an identity check (review-sec, index.ts:124).
test("T21: re-init того же имени во время confirm → отказ, approval не пишется на новое поколение", async () => {
  const h = setup();
  await h.run({ action: "init", task: "task-a", mode: "full", track: "engineering" });
  // requirements → architecture (the free transition before the approval gate).
  await h.run({ action: "advance" });
  assert.equal(h.readState().stage, "architecture", "задача A доведена до architecture");
  const freshCreated = "2026-11-19T12:00:00Z";
  let dialogMessage = "";
  h.ctx.ui.confirm = async (_title: string, message: string) => {
    dialogMessage = message;
    // While the dialog is open, a re-init of the same task name replaces the file:
    // same task, new created_at, approvals back to null — a fresh generation.
    writeFileSync(
      h.statePath,
      `${JSON.stringify(
        {
          version: 2,
          task: "task-a",
          mode: "full",
          stage: "requirements",
          created_at: freshCreated,
          updated_at: freshCreated,
          approvals: { plan: null, spec: null },
        },
        null,
        2,
      )}\n`,
    );
    return true;
  };
  const res = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  // The dialog was rendered from the old generation (stage=architecture), not the new one.
  assert.ok(
    dialogMessage.includes("task-a") && dialogMessage.includes("stage=architecture"),
    `диалог показан по старому поколению: ${dialogMessage}`,
  );
  const latest = h.readState();
  assert.equal(latest.created_at, freshCreated, "файл — новое поколение, не перезаписано старым");
  assert.equal(latest.approvals.plan, null, "approval не записан на новое поколение");
  assert.equal(res.isError, true, "отказ: created_at поколения сменился во время подтверждения");
  assertContentDetails(res, "request_approval (re-init of same task during confirm)");
});

// --- T17: unknown action hits the switch default (M3) --------------------------

test("T17: действие вне enum → отказ «неизвестное действие», а не undefined", async () => {
  const h = setup();
  await h.run({ action: "init", task: "t17-task", mode: "quick", track: "engineering" });
  const res = await h.run({ action: "bogus" });
  assert.ok(res, `execute возвращает ToolResult, а не undefined: ${res}`);
  assert.equal(res.isError, true, "действие вне enum — отказ");
  assert.ok(
    JSON.stringify(res.content).includes("неизвестное действие"),
    `refuse называет неизвестное действие: ${JSON.stringify(res.content)}`,
  );
});

// --- T18: file idempotency of re-confirming an approval (M6 / R2) ------------

test("T18: повторное подтверждение того же approval не меняет файл (байты и mtime)", async () => {
  const h = setup();
  await h.run({ action: "init", task: "t18-task", mode: "standard", track: "engineering" });
  const first = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.ok(!first.isError, `первое подтверждение: ${JSON.stringify(first.content)}`);
  const bytesBefore = readFileSync(h.statePath);
  const mtimeBefore = statSync(h.statePath).mtimeMs;
  const again = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.ok(!again.isError, `идемпотентный успех: ${JSON.stringify(again.content)}`);
  assert.equal(
    statSync(h.statePath).mtimeMs,
    mtimeBefore,
    "mtime не изменился: no-op без saveState",
  );
  assert.deepEqual(readFileSync(h.statePath), bytesBefore, "байты файла не изменились");
});

// --- T19: confirm dialog carries stage/mode context (N7) -----------------------

test("T19: сообщение confirm содержит stage и mode из state", async () => {
  const h = setup();
  await h.run({ action: "init", task: "t19-task", mode: "standard", track: "engineering" });
  let message = "";
  h.ctx.ui.confirm = async (_title: string, msg: string) => {
    message = msg;
    return true;
  };
  const res = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.ok(!res.isError, `подтверждение: ${JSON.stringify(res.content)}`);
  // Nit fix (review-tests): assert the VALUES from the state file, not just the labels —
  // a hardcoded "stage=" with junk (e.g. stage=undefined) must fail.
  const st = h.readState();
  assert.ok(
    message.includes(`stage=${st.stage}`),
    `диалог показывает stage из state (${st.stage}): ${message}`,
  );
  assert.ok(
    message.includes(`mode=${st.mode}`),
    `диалог показывает mode из state (${st.mode}): ${message}`,
  );
});

// --- T22 integration: previous schema shape through the tool seam (F1) ------

// R1: a state file of the previous schema (version 1 with slices) is damaged input:
// it must be refused cleanly by execute — never an escaping error, and never a silent
// overwrite of a file that holds someone else's work.
test("T22: файл прежней схемы (version 1, slices) → execute отказывает чисто, не TypeError", async () => {
  const h = setup();
  await h.run({ action: "init", task: "t22-task", mode: "quick", track: "engineering" });
  const legacy = {
    version: 1,
    task: "t22-task",
    mode: "quick",
    stage: "slices",
    created_at: "2026-11-19T10:00:00Z",
    updated_at: "2026-11-19T10:00:00Z",
    approvals: { plan: null, openspec: null },
    slices: [],
  };
  writeFileSync(h.statePath, `${JSON.stringify(legacy, null, 2)}\n`);
  const bytes = readFileSync(h.statePath, "utf8");
  let res: any;
  let thrown: unknown = null;
  try {
    res = await h.run({ action: "show" });
  } catch (e) {
    thrown = e;
  }
  assert.equal(thrown, null, `execute не должен бросать исключение: ${thrown}`);
  assert.ok(res, "execute возвращает ToolResult");
  assert.equal(res.isError, true, "файл прежней схемы → чистый отказ refuse");
  assert.ok(JSON.stringify(res.content).length > 0, "отказ содержит объяснение");
  assert.ok(
    JSON.stringify(res.content).includes("version 2"),
    `отказ называет ожидаемую схему (version 2): ${JSON.stringify(res.content)}`,
  );
  assert.equal(readFileSync(h.statePath, "utf8"), bytes, "файл не изменён");
});

// --- T7: pipeline_gate (R5 / D8) --------------------------------------------

// Review-contract fixtures (references/review-contract.md) — field names, hex
// lengths, severity/verdict sets come from the contract, never from the code.
const BASE_COMMIT = "0123456789abcdef0123456789abcdef01234567";
const DIFF_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";

function validReview(): any {
  return {
    reviewer: "review-arch",
    base_commit: BASE_COMMIT,
    diff_sha256: DIFF_SHA256,
    summary_for_user: "Замечаний нет: проверен дифф целиком.",
    findings: [
      {
        severity: "minor",
        file: "core.ts:1",
        issue: "улучшение",
        what_happens: "Читателю приходится догадываться о причине ветки.",
        impact: "none: readability only",
        evidence: [{ file: "core.ts:1", quote: "if (x) return;" }],
      },
    ],
    unverified: [],
    verdict: "approve",
  };
}

// R7 scenario «Отчёт ревью с нарушением контракта»: no verdict + an out-of-set
// severity — both violations in one file, so a correct report names this file.
function invalidReview(): any {
  return {
    reviewer: "review-tests",
    base_commit: BASE_COMMIT,
    diff_sha256: DIFF_SHA256,
    summary_for_user: "Отчёт без вердикта и с неизвестной severity.",
    findings: [{ severity: "blocker", file: "core.ts:2", issue: "проблема" }],
    unverified: [],
  };
}

function plantReviews(h: any, files: Record<string, unknown>): string {
  const dir = join(h.cwd, ".pi", "reviews");
  mkdirSync(dir, { recursive: true });
  for (const [name, data] of Object.entries(files)) {
    writeFileSync(join(dir, name), `${JSON.stringify(data, null, 2)}\n`);
  }
  return dir;
}

function plantSpec(h: any, task: string): string {
  const dir = join(h.cwd, "spec", "changes", task);
  mkdirSync(dir, { recursive: true });
  for (const f of ["intent.md", "billing.md"]) {
    writeFileSync(join(dir, f), `# ${f}\n`);
  }
  return dir;
}

function resultText(res: any): string {
  return `${JSON.stringify(res.content)}${JSON.stringify(res.details)}`;
}

test("T7: pipeline_gate → pi.exec python3 + run_gate.py, --task из state, ledger и '--' по контракту", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "t7-task", mode: "quick", track: "engineering" });
  const res = await h.runNamed("pipeline_gate", {
    gate: "tests",
    actor: "qa",
    command: ["node", "--test"],
  });
  assert.ok(!res.isError, `запуск gate не должен отказывать: ${JSON.stringify(res.content)}`);
  assert.equal(execCalls.length, 1, "ровно один вызов pi.exec");
  const call = execCalls[0];
  assert.equal(call.cmd, "python3", "исполнитель — python3, без shell");
  assert.equal(call.args[0], RUN_GATE, "первый аргумент — путь run_gate.py");
  assert.deepEqual(
    call.args.slice(1),
    [
      "--task", "t7-task",
      "--ledger", join(h.cwd, ".pi", "gates.jsonl"),
      "--gate", "tests",
      "--actor", "qa",
      "--", "node", "--test",
    ],
    "argv по CLI-контракту run_gate.py; --task взят из активного состояния, а не из параметров LLM",
  );
});

test("T7: схема параметров pipeline_gate — gate/actor/command; task и ledger передать нельзя", () => {
  const tool = tools.get("pipeline_gate");
  assert.ok(tool, "инструмент pipeline_gate зарегистрирован");
  const props = tool.parameters?.properties ?? {};
  for (const key of ["gate", "actor", "command"]) {
    assert.ok(key in props, `параметр ${key} есть в схеме`);
  }
  assert.ok(!("task" in props), "task не параметр LLM — только из состояния (R5)");
  assert.ok(!("ledger" in props), "ledger не параметр LLM — путь из проекта (R5)");
});

test("T7: реальный exit exec отражён в details/сообщении", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "t7-exit", mode: "quick", track: "engineering" });
  h.setExec({ stdout: "", stderr: "command failed", code: 73 });
  const res = await h.runNamed("pipeline_gate", {
    gate: "tests",
    actor: "worker",
    command: ["false"],
  });
  const seen = `${JSON.stringify(res.details)}${JSON.stringify(res.content)}`;
  assert.ok(
    res.details?.exit === 73 || /(^|[^0-9])73([^0-9]|$)/.test(seen),
    `exit 73 реального exec отражён в результате: details=${JSON.stringify(res.details)} content=${JSON.stringify(res.content)}`,
  );
});

test("T7: исключение pi.exec → isError с объяснением, а не убегающее исключение", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "t7-throw", mode: "quick", track: "engineering" });
  h.setExecError(new Error("spawn ENOENT"));
  let res: any = null;
  let thrown: unknown = null;
  try {
    res = await h.runNamed("pipeline_gate", {
      gate: "lint",
      actor: "worker",
      command: ["make", "lint"],
    });
  } catch (e) {
    thrown = e;
  }
  assert.equal(thrown, null, `execute не должен бросать: ${thrown}`);
  assert.ok(res, "execute возвращает ToolResult");
  assert.equal(res.isError, true, "исключение exec → isError (R5: запись в ledger не фальсифицируется)");
  assert.ok(JSON.stringify(res.content).length > 0, "isError с описанием ошибки");
});

test("T7: без активной задачи → isError, pi.exec не вызывается", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  const res = await h.runNamed("pipeline_gate", {
    gate: "tests",
    actor: "qa",
    command: ["true"],
  });
  assert.equal(res.isError, true, "без активной задачи — отказ");
  assert.ok(JSON.stringify(res.content).length > 0, "отказ с объяснением");
  assert.equal(execCalls.length, 0, "без состояния запускать нечего: pi.exec не вызывается");
});

// --- T11: pipeline_check (R7 / D8) -------------------------------------------

test("T11: pipeline_check в full — issues невалидного отчёта в отчёте; argv check_gates.py по контракту", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  // Legacy v2 без track (D-8/R-5): прежнее состояние остаётся без зрелости и
  // требует артефакты спеки — именно эти ветки проверяет T11.
  writeLegacyState(h, { task: "t11-task", mode: "full", stage: "requirements" });
  plantReviews(h, { "valid.json": validReview(), "bad-report.json": invalidReview() });
  plantSpec(h, "t11-task");
  const res = await h.runNamed("pipeline_check", {});

  // (c) argv of the reused script: mode/task from state, ledger positional.
  const call = execCalls.find((c) => c.args.some((a) => a.endsWith("check_gates.py")));
  assert.ok(call, `pi.exec вызван с check_gates.py: ${JSON.stringify(execCalls)}`);
  assert.equal(call.cmd, "python3", "исполнитель — python3, без shell");
  assert.deepEqual(
    call.args,
    [
      CHECK_GATES,
      "--mode", "full",
      "--task", "t11-task",
      join(h.cwd, ".pi", "gates.jsonl"),
      "--reviews", join(h.cwd, ".pi", "reviews"),
    ],
    "argv по CLI-контракту check_gates.py: --mode из state, ledger позиционный (без --ledger), --reviews = <cwd>/.pi/reviews",
  );
  assert.ok(!call.args.includes("--ledger"), "флаг --ledger отсутствует: ledger позиционный");

  // (a) the report names the contract violations of the invalid report.
  const text = resultText(res);
  assert.ok(
    text.includes("bad-report.json"),
    `невалидный файл назван в отчёте: ${text}`,
  );
  assert.ok(
    text.includes("verdict"),
    `конкретная проблема файла (отсутствует verdict): ${text}`,
  );
});

test("T11: pipeline_check в full без артефактов спеки → отчёт перечисляет недостающие файлы", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeLegacyState(h, { task: "t11-task", mode: "full", stage: "requirements" });
  plantReviews(h, { "valid.json": validReview() });
  // spec/changes/t11-task/ не создаётся вовсе — intent.md и дельта недостающи.
  const res = await h.runNamed("pipeline_check", {});
  const text = resultText(res);
  for (const f of ["intent.md", "<capability>.md"]) {
    assert.ok(
      text.includes(f),
      `недостающий артефакт ${f} перечислен в отчёте: ${text}`,
    );
  }
});

test("T11: pipeline_check в standard проверяет reviews и требует артефакты спеки", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeLegacyState(h, { task: "t11-std", mode: "standard", stage: "requirements" });
  plantReviews(h, { "bad-report.json": invalidReview() });
  const res = await h.runNamed("pipeline_check", {});

  const call = execCalls.find((c) => c.args.some((a) => a.endsWith("check_gates.py")));
  assert.ok(call, `pi.exec вызван с check_gates.py: ${JSON.stringify(execCalls)}`);
  const modeAt = call.args.indexOf("--mode");
  assert.ok(modeAt >= 0, `--mode в argv: ${JSON.stringify(call.args)}`);
  assert.equal(call.args[modeAt + 1], "standard", "--mode из state");

  const text = resultText(res);
  assert.ok(
    text.includes("bad-report.json") && text.includes("verdict"),
    `reviews проверяются и в standard: ${text}`,
  );
  // Both scripts always run: the spec delta is structurally checked in every mode.
  assert.ok(
    execCalls.some((c) => c.args.some((a) => a.endsWith("spec_check.py"))),
    `spec_check.py запускается и в standard: ${JSON.stringify(execCalls)}`,
  );
  assert.ok(
    text.includes("intent.md") && text.includes("<capability>.md"),
    `недостающие артефакты спеки перечислены и в standard: ${text}`,
  );
});

// --- T9/T13: Transition Guard on the real pi.on hook (R6 / R9 / D5) --------

// SDK contract (pi-coding-agent dist/core/extensions/types.d.ts + runner.js
// emitToolCall): handlers registered via pi.on("tool_call") are called as
// handler(event, ctx); a truthy result { block?, reason? } with block:true is
// returned to the host, which then skips tool execution — the handler result
// is the execution gate, so the event never reaches the tool body.
async function emitToolCall(event: any, cwd: string): Promise<any> {
  const list = hooks.get("tool_call") ?? [];
  assert.ok(
    list.length > 0,
    'фабрика зарегистрировала обработчик pi.on("tool_call") (S3: R6/R9)',
  );
  const ctx: any = { cwd, hasUI: true, ui: { confirm: async () => true }, signal: undefined };
  let result: any;
  for (const handler of list) {
    const r = await handler(event, ctx);
    if (r) {
      result = r;
      if (result.block) break;
    }
  }
  return result;
}

function toolCall(toolName: string, input: Record<string, unknown>): any {
  return { type: "tool_call", toolCallId: "call_guard", toolName, input };
}

// --- Manual activation: pipeline tools stay hidden until the user asks ------

async function emitInput(text: string): Promise<void> {
  for (const handler of hooks.get("input") ?? []) {
    await handler({ text, source: "interactive" }, { cwd: process.cwd() });
  }
}

test("pipeline tools hidden by default, activated only by an explicit dev-pipeline request", async () => {
  const names = ["pipeline_state", "pipeline_gate", "pipeline_check", "validate_spec", "list_scenarios",
      "get_scenario", "generate_scenario_test", "run_scenario", "get_scenario_trace", "analyze_impact",
      "check_spec_drift", "get_scenario_code", "generate_regression_test", "verify_acceptance", "freeze_scenarios",
      "generate_api_client", "check_api_client"];
  for (const name of names) {
    assert.equal(tools.get(name)?.defaultActive, false, `${name} зарегистрирован неактивным`);
    assert.ok(!activeTools.includes(name), `${name} не активен до запроса`);
  }
  await emitInput("посмотри, почему падает тест в backend/");
  assert.ok(!activeTools.includes("pipeline_state"), "обычный запрос не включает pipeline");
  for (const text of ["/dev-pipeline перенести обвязку", "/skill:dev-pipeline", "работай по dev-pipeline"]) {
    activeTools = ["read"];
    await emitInput(text);
    for (const name of names) assert.ok(activeTools.includes(name), `«${text}» включает ${name}`);
  }
  assert.ok(activeTools.includes("read"), "активация не сбрасывает остальные инструменты");
  const before = activeTools.length;
  await emitInput("/dev-pipeline ещё раз");
  assert.equal(activeTools.length, before, "повторная активация не дублирует инструменты");
});

// The guard scenario state written directly: implementation without approvals
// cannot be produced through the init → submit step machine, and R6 treats any
// active state file as the guard's trigger.
function writeGuardState(h: any, over: Record<string, unknown> = {}): void {
  mkdirSync(join(h.cwd, ".pi"), { recursive: true });
  writeFileSync(
    h.statePath,
    `${JSON.stringify(
      {
        version: 2,
        task: "guard-task",
        mode: "standard",
        stage: "implementation",
        created_at: "2026-11-21T10:00:00Z",
        updated_at: "2026-11-21T10:00:00Z",
        approvals: { plan: null, spec: null },
        ...over,
      },
      null,
      2,
    )}\n`,
  );
}

test("T9: tool_call subagent worker/qa при stage=implementation без approvals → {block:true, reason}", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeGuardState(h);
  for (const agent of ["worker", "qa"]) {
    const res = await emitToolCall(toolCall("subagent", { agent, task: "implement" }), h.cwd);
    assert.ok(res, `${agent}: обработчик вернул результат`);
    // block:true → runner emitToolCall returns early and the host never runs
    // the tool body: this result IS the no-execution guarantee.
    assert.equal(
      res.block,
      true,
      `${agent}: block:true (выполнение останавливается хостом), получено ${JSON.stringify(res)}`,
    );
    assert.ok(String(res.reason ?? "").length > 0, `${agent}: reason непустой`);
    assert.ok(String(res.reason).includes(agent), `${agent}: reason называет агента: ${res.reason}`);
    assert.ok(
      /approv|plan|подтвержд/i.test(String(res.reason)),
      `${agent}: reason называет незакрытый гейт: ${res.reason}`,
    );
    assert.equal(execCalls.length, 0, `${agent}: guard ничего не запускает через pi.exec`);
  }
});

test("T9: tool_call subagent reviewer при активной задаче → проходит (не block)", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeGuardState(h);
  const res = await emitToolCall(toolCall("subagent", { agent: "reviewer", task: "review" }), h.cwd);
  assert.ok(!res || res.block !== true, `reviewer не блокируется: ${JSON.stringify(res)}`);
});

test("T9: tool_call subagent без файла состояния и в quick → проходит", async (t) => {
  const noState = setup();
  t.after(() => rmSync(noState.cwd, { recursive: true, force: true }));
  const res1 = await emitToolCall(toolCall("subagent", { agent: "worker" }), noState.cwd);
  assert.ok(!res1 || res1.block !== true, `без state-файла: ${JSON.stringify(res1)}`);

  const quick = setup();
  t.after(() => rmSync(quick.cwd, { recursive: true, force: true }));
  writeGuardState(quick, { mode: "quick" });
  const res2 = await emitToolCall(toolCall("subagent", { agent: "worker" }), quick.cwd);
  assert.ok(!res2 || res2.block !== true, `mode=quick: ${JSON.stringify(res2)}`);
});

test("T9: битый state-файл → fail-closed block для subagent; прочие инструменты не затронуты", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  mkdirSync(join(h.cwd, ".pi"), { recursive: true });
  writeFileSync(h.statePath, "{ this is not json");

  const blocked = await emitToolCall(toolCall("subagent", { agent: "worker" }), h.cwd);
  assert.ok(blocked, "битый файл → обработчик вернул результат");
  assert.equal(blocked.block, true, `битый файл → fail-closed block: ${JSON.stringify(blocked)}`);
  assert.ok(String(blocked.reason ?? "").length > 0, "reason непустой");

  const other = await emitToolCall(toolCall("bash", { command: "ls" }), h.cwd);
  assert.ok(!other || other.block !== true, `прочий инструмент не блокируется: ${JSON.stringify(other)}`);
});

// --- T13: R9 subagent_launch through the same tool_call hook ----------------
// subagent_launch is a registerTool tool, so it fires a tool_call event with
// toolName "subagent_launch" — the same hook covers it (design D5/R9).

test("T13: tool_call subagent_launch agent=worker при незакрытых гейтах → блок с причиной", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeGuardState(h);
  const res = await emitToolCall(
    toolCall("subagent_launch", { workflowRunId: "wr-1", key: "child-1", agent: "worker" }),
    h.cwd,
  );
  assert.ok(res, "обработчик вернул результат");
  assert.equal(res.block, true, `worker блокируется: ${JSON.stringify(res)}`);
  assert.ok(String(res.reason ?? "").length > 0, "reason непустой");
  assert.ok(String(res.reason).includes("worker"), `reason называет worker: ${res.reason}`);
});

test("T13: tool_call subagent_launch без agent и с architect → проходит", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeGuardState(h);
  const noAgent = await emitToolCall(
    toolCall("subagent_launch", { workflowRunId: "wr-1", key: "child-1" }),
    h.cwd,
  );
  assert.ok(!noAgent || noAgent.block !== true, `без agent: ${JSON.stringify(noAgent)}`);
  const architect = await emitToolCall(
    toolCall("subagent_launch", { workflowRunId: "wr-1", key: "child-2", agent: "architect" }),
    h.cwd,
  );
  assert.ok(!architect || architect.block !== true, `architect: ${JSON.stringify(architect)}`);
});

// --- T30/T31: красный гейт — результат, а не успех (R5, D6 m18/m19) -------
// T7-оракул «exit отражён» — дизъюнкция `details?.exit === 73 || /73/.test(seen)`
// маскирует регрессию details.exit: следующие тесты — строгие.

test("T30: красный гейт (exec exit 73) → isError:true и details.exit 73, а не успешный результат", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "t30-red", mode: "quick", track: "engineering" });
  h.setExec({ stdout: "", stderr: "command failed", code: 73 });
  const res = await h.runNamed("pipeline_gate", {
    gate: "tests",
    actor: "qa",
    command: ["false"],
  });
  assert.equal(
    res.isError,
    true,
    `exit≠0 → isError (R5: красный гейт — результат, не успех): ${JSON.stringify(res.content)}`,
  );
  assert.equal(res.details?.exit, 73, "details.exit отражает реальный exit exec");
});

test("T31: строгий оракул details.exit === 73 — без дизъюнкции с content (T7-оракул слабый)", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "t31-exit", mode: "quick", track: "engineering" });
  h.setExec({ stdout: "", stderr: "command failed", code: 73 });
  const res = await h.runNamed("pipeline_gate", {
    gate: "tests",
    actor: "qa",
    command: ["false"],
  });
  // Строго поле details.exit: fallback на /73/ в content здесь недопустим.
  assert.equal(
    res.details.exit,
    73,
    `details.exit === 73 строго: ${JSON.stringify(res.details)}`,
  );
});

// --- UC-1.S1/S2: зрелость (track) независима от риска (mode) ----------------
// Оракул: UC-1.S1/S2 в spec/changes/risk-based-dev-pipeline/pipeline.md.
// track=exploration не требует полной спецификации, но требует подтверждения
// цели/границ/критериев через существующее подтверждение plan.

// D-2: подтверждение исследования содержит цель, границы и критерии. Общая
// фикстура для exploration-вызовов request_approval — значения различимы, чтобы
// подмена одного поля другим была видна.
const EXPLORATION_TRIO = {
  goal: "выяснить, какой формат журнала гейтов выдержит параллельную запись",
  boundaries: "только scripts/check_gates.py и чтение журнала; run_gate.py не меняется",
  success_criteria: "параллельная запись не теряет строки и все прежние тесты зелёные",
} as const;

test("uc1s1: init с track=exploration сохраняет зрелость и риск независимо и показывает их", async (t) => {
  for (const mode of ["quick", "full"] as const) {
    // D9: init заменяет только завершённую задачу — каждый риск в своём cwd.
    const h = setup();
    t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
    const res = await h.run({
      action: "init",
      task: `explore-${mode}`,
      mode,
      track: "exploration",
    });
    assert.ok(
      !res.isError,
      `init track=exploration mode=${mode}: ${resultText(res)}`,
    );
    const st = h.readState();
    assert.equal(st.track, "exploration", "зрелость сохранена как exploration");
    assert.equal(st.mode, mode, "риск сохранён без изменений");
    const shown = await h.run({ action: "show" });
    assert.ok(!shown.isError, `show: ${resultText(shown)}`);
    assert.equal(
      shown.details.state.track,
      "exploration",
      "details.state отдаёт зрелость",
    );
    assert.match(
      resultText(shown),
      /exploration/,
      "зрелость отображается в выводе show",
    );
  }
});

test("uc1s1: switch задаёт зрелость и риск независимо от прежнего состояния", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "eng-task", mode: "full", track: "engineering" });
  const res = await h.run({
    action: "switch",
    task: "explore-task",
    mode: "standard",
    track: "exploration",
  });
  assert.ok(!res.isError, `switch track=exploration: ${resultText(res)}`);
  const st = h.readState();
  assert.equal(st.task, "explore-task");
  assert.equal(st.track, "exploration", "switch сохранил зрелость");
  assert.equal(st.mode, "standard", "switch сохранил риск отдельно от зрелости");
});

test("uc1s2: exploration architecture→implementation без подтверждения цели отклонён", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "explore-s2", mode: "standard", track: "exploration" });
  const toArch = await h.run({ action: "advance" });
  assert.ok(!toArch.isError, `requirements→architecture: ${resultText(toArch)}`);
  assert.equal(h.readState().stage, "architecture");

  const blocked = await h.run({ action: "advance" });
  assert.equal(
    blocked.isError,
    true,
    `без подтверждения цели переход отклонён: ${resultText(blocked)}`,
  );
  const st = h.readState();
  assert.equal(st.stage, "architecture", "стадия не продвинулась");
  assert.equal(st.task, "explore-s2", "сохранённая задача не уничтожена");
  assert.ok(!st.approvals.plan, "plan approval не записан");
});

test("uc1s2: exploration architecture→implementation после подтверждения plan без spec", async (t) => {
  const h = setup({ hasUI: true, confirm: true });
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  let confirmations = 0;
  h.ctx.ui.confirm = async () => {
    confirmations++;
    return true;
  };
  await h.run({ action: "init", task: "explore-s2b", mode: "standard", track: "exploration" });
  assert.ok(!(await h.run({ action: "advance" })).isError, "requirements→architecture свободен");
  assert.equal(h.readState().stage, "architecture");

  const approval = await h.run({ action: "request_approval", kind: "plan", ...EXPLORATION_TRIO });
  assert.ok(!approval.isError, `подтверждение цели/границ/критериев: ${resultText(approval)}`);
  assert.equal(confirmations, 1, "подтверждение запрошено через ui.confirm");
  assert.equal(h.readState().approvals.spec, null, "полная спека не подтверждалась");

  const advance = await h.run({ action: "advance" });
  assert.ok(!advance.isError, `architecture→implementation: ${resultText(advance)}`);
  const st = h.readState();
  assert.equal(st.stage, "implementation", "переход выполнен");
  assert.equal(st.approvals.spec, null, "полная спецификация не требуется");
});

test("uc1s2: exploration mode=quick с отсутствующим plan тоже блокирует transition", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "explore-quick", mode: "quick", track: "exploration" });
  const toArch = await h.run({ action: "advance" });
  assert.ok(!toArch.isError, `requirements→architecture: ${resultText(toArch)}`);
  assert.equal(h.readState().stage, "architecture");

  const blocked = await h.run({ action: "advance" });
  assert.equal(
    blocked.isError,
    true,
    `exploration без подтверждения цели блокируется и при quick: ${resultText(blocked)}`,
  );
  assert.equal(h.readState().stage, "architecture", "стадия не продвинулась");
});

// --- UC-1.S3 / UC-1.S4: legacy v2 state without the maturity flag (R-1) -----

// A version-2 state written before `track` existed: exactly the shape the extension
// itself wrote (T2 / writeGuardState), with no maturity key at all.
function writeLegacyState(h: any, over: Record<string, unknown> = {}): string {
  mkdirSync(join(h.cwd, ".pi"), { recursive: true });
  const bytes = `${JSON.stringify(
    {
      version: 2,
      task: "legacy-task",
      mode: "full",
      stage: "architecture",
      created_at: "2026-11-30T10:00:00Z",
      updated_at: "2026-11-30T10:00:00Z",
      approvals: { plan: null, spec: null },
      ...over,
    },
    null,
    2,
  )}\n`;
  writeFileSync(h.statePath, bytes);
  return bytes;
}

// T15/T20 pattern: a refusal may surface as an isError result or as a thrown error;
// both mean the transition did not happen. Only "ok" is a silent success.
async function runOutcome(p: Promise<any>): Promise<"ok" | "refused" | "blocked"> {
  return p.then(
    (r: any) => (r && !r.isError ? "ok" : "refused"),
    () => "blocked",
  );
}

test("uc1s3: состояние version=2 без track читается как engineering, стадия и подтверждения сохранены", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  const planApproved = "2026-11-30T09:00:00Z";
  writeLegacyState(h, { approvals: { plan: planApproved, spec: null } });

  const shown = await h.run({ action: "show" });
  assert.ok(!shown.isError, `show по старому состоянию: ${resultText(shown)}`);
  const st = shown.details.state;
  assert.equal(st.track, "engineering", "состояние без признака зрелости трактуется как engineering");
  assert.equal(st.stage, "architecture", "стадия сохранена");
  assert.equal(st.task, "legacy-task", "задача сохранена");
  assert.equal(st.approvals.plan, planApproved, "сохранённое подтверждение не потеряно");
  assert.equal(st.approvals.spec, null, "незавершённое подтверждение не додумано");

  const onDisk = h.readState();
  assert.equal(onDisk.version, 2, "версия состояния не подменена при чтении");
  assert.equal(onDisk.stage, "architecture", "чтение не сдвинуло стадию в файле");
  assert.equal(onDisk.approvals.plan, planApproved, "чтение не перезаписало подтверждение");
  assert.equal(onDisk.approvals.spec, null, "чтение не записало мнимое подтверждение");
});

test("uc1s3: незавершённое обязательное согласование старого состояния не обходится", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeLegacyState(h, {
    approvals: { plan: "2026-11-30T09:00:00Z", spec: null },
  });

  const blocked = await h.run({ action: "advance" });
  assert.equal(
    blocked.isError,
    true,
    `architecture→implementation без spec отклонён и для старого состояния: ${resultText(blocked)}`,
  );
  const st = h.readState();
  assert.equal(st.stage, "architecture", "стадия не продвинулась");
  assert.equal(st.approvals.spec, null, "spec approval не выдуман");
  assert.equal(st.task, "legacy-task", "сохранённая задача не уничтожена");
});

test("uc1s3: старое состояние с обоими согласованиями не отбраковывается как повреждённое", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  const planApproved = "2026-11-30T09:00:00Z";
  const specApproved = "2026-11-30T09:30:00Z";
  writeLegacyState(h, {
    approvals: { plan: planApproved, spec: specApproved },
  });

  const advanced = await h.run({ action: "advance" });
  assert.ok(
    !advanced.isError,
    `architecture→implementation при подтверждённых plan+spec: ${resultText(advanced)}`,
  );
  const st = h.readState();
  assert.equal(st.stage, "implementation", "переход выполнен");
  assert.equal(st.approvals.plan, planApproved, "подтверждение plan сохранено");
  assert.equal(st.approvals.spec, specApproved, "подтверждение spec сохранено");
});

test("uc1s4: повреждённый JSON → отказ без перезаписи байтов", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  mkdirSync(join(h.cwd, ".pi"), { recursive: true });
  const damaged = '{"version": 2, "task": "trunc"';
  writeFileSync(h.statePath, damaged);

  assert.notEqual(
    await runOutcome(h.run({ action: "advance" })),
    "ok",
    "advance по повреждённому JSON не должен рапортовать успех",
  );
  assert.equal(readFileSync(h.statePath, "utf8"), damaged, "повреждённые байты не перезаписаны");
});

test("uc1s4: неизвестная зрелость внутри состояния → отказ без перезаписи", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  // approvals подтверждены: без проверки зрелости этот переход прошёл бы, поэтому
  // отказ можно объяснить только неизвестным track.
  const bytes = writeLegacyState(h, {
    track: "research",
    approvals: { plan: "2026-11-30T09:00:00Z", spec: "2026-11-30T09:30:00Z" },
  });

  assert.notEqual(
    await runOutcome(h.run({ action: "advance" })),
    "ok",
    "неизвестный track в состоянии должен отклоняться",
  );
  assert.equal(readFileSync(h.statePath, "utf8"), bytes, "файл с неизвестным track не перезаписан");
});

test("uc1s4: некорректный явно переданный track → отказ без создания и перезаписи состояния", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));

  assert.notEqual(
    await runOutcome(h.run({ action: "init", task: "bogus-track", mode: "full", track: "research" })),
    "ok",
    "init с неизвестным track должен отказывать",
  );
  assert.ok(!existsSync(h.statePath), "состояние не создано при некорректном track");

  const valid = await h.run({ action: "init", task: "valid-task", mode: "full", track: "engineering" });
  assert.ok(!valid.isError, `init корректной задачи: ${resultText(valid)}`);
  const bytes = readFileSync(h.statePath, "utf8");

  assert.notEqual(
    await runOutcome(h.run({ action: "switch", task: "other-task", mode: "full", track: "research" })),
    "ok",
    "switch с неизвестным track должен отказывать",
  );
  assert.equal(
    readFileSync(h.statePath, "utf8"),
    bytes,
    "отказ по некорректному track не перезаписал активное состояние",
  );
});

// --- UC-1.S2: dispatch guard учитывает зрелость (D: exploration) ------------
// Оракул: UC-1.S2 «подтверждения цели, границ и критериев» — для exploration
// материальное согласование это plan; полная спека не требуется, поэтому
// подтверждённый plan в implementation открывает делегирование worker/qa.
// Состояние получено настоящим переходом (request_approval → advance), а не
// записью файла: guard проверяется на достижимом state.

test("uc1s2: exploration в implementation с подтверждённым plan не блокирует worker/qa", async (t) => {
  const h = setup({ hasUI: true, confirm: true });
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "explore-guard", mode: "standard", track: "exploration" });
  assert.ok(!(await h.run({ action: "advance" })).isError, "requirements→architecture свободен");
  const approval = await h.run({ action: "request_approval", kind: "plan", ...EXPLORATION_TRIO });
  assert.ok(!approval.isError, `подтверждение цели/границ/критериев: ${resultText(approval)}`);
  const toImpl = await h.run({ action: "advance" });
  assert.ok(!toImpl.isError, `architecture→implementation: ${resultText(toImpl)}`);

  const st = h.readState();
  assert.equal(st.stage, "implementation", "предусловие: стадия implementation");
  assert.equal(st.track, "exploration", "предусловие: зрелость exploration");
  assert.equal(typeof st.approvals.plan, "string", "предусловие: plan подтверждён");
  assert.equal(st.approvals.spec, null, "предусловие: spec не подтверждён");

  for (const agent of ["worker", "qa"]) {
    const res = await emitToolCall(toolCall("subagent", { agent, task: "implement" }), h.cwd);
    assert.ok(
      !res || res.block !== true,
      `${agent}: подтверждённый plan в exploration открывает делегирование, получено ${JSON.stringify(res)}`,
    );
  }
});

test("uc1s2: exploration в implementation без подтверждённого plan блокирует worker/qa", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  // Недостижимое через действия состояние (переход без plan отклоняется),
  // поэтому guard проверяется на файле — R6 считает любой активный state триггером.
  writeGuardState(h, { track: "exploration", approvals: { plan: null, spec: null } });

  for (const agent of ["worker", "qa"]) {
    const res = await emitToolCall(toolCall("subagent", { agent, task: "implement" }), h.cwd);
    assert.ok(res, `${agent}: обработчик вернул результат`);
    assert.equal(res.block, true, `${agent}: без подтверждения цели блок: ${JSON.stringify(res)}`);
    assert.ok(String(res.reason ?? "").length > 0, `${agent}: reason непустой`);
  }
});

// --- UC-5.S4: исследование не требует фиктивной полной дельты --------------
// Оракул: UC-5.S4 в spec/changes/risk-based-dev-pipeline/pipeline.md.
// Отсутствие spec/changes/<task>/ не мешает ни завершению исследования, ни
// отчёту pipeline_check; отказ ledger/reviews и красные проверки не подменяются.

test("uc5s4: exploration завершается до done без фиктивной дельты спеки", async (t) => {
  const h = setup({ hasUI: true, confirm: true });
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "explore-done", mode: "standard", track: "exploration" });
  assert.ok(!(await h.run({ action: "advance" })).isError, "requirements→architecture свободен");
  const approval = await h.run({ action: "request_approval", kind: "plan", ...EXPLORATION_TRIO });
  assert.ok(!approval.isError, `подтверждение цели: ${resultText(approval)}`);

  for (const step of ["architecture→implementation", "implementation→verification"]) {
    const r = await h.run({ action: "advance" });
    assert.ok(!r.isError, `${step}: ${resultText(r)}`);
  }
  assert.equal(h.readState().stage, "verification", "предусловие: стадия verification");

  h.setExec({ stdout: "all gates green", stderr: "", code: 0 });
  const before = execCalls.length;
  const done = await h.run({ action: "advance" });
  assert.ok(!done.isError, `verification→done при зелёных проверках: ${resultText(done)}`);

  const gateCall = execCalls.slice(before).find((c) => c.args.some((a) => a.endsWith("check_gates.py")));
  assert.ok(gateCall, `проверки были запущены перед done: ${JSON.stringify(execCalls.slice(before))}`);
  const st = h.readState();
  assert.equal(st.stage, "done", "исследование завершено");
  assert.ok(
    !existsSync(join(h.cwd, "spec", "changes", "explore-done")),
    "фиктивная spec/changes/<task> для завершения не понадобилась",
  );
  assert.equal(st.approvals.spec, null, "подтверждение спеки не выдумано");
});

test("uc5s4: красные проверки не дают исследованию завершиться", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeGuardState(h, {
    task: "explore-red",
    track: "exploration",
    stage: "verification",
    approvals: { plan: "2026-11-30T09:00:00Z", spec: null },
  });

  h.setExec({ stdout: "", stderr: "gates failed", code: 73 });
  const res = await h.run({ action: "advance" });
  assert.equal(
    res.isError,
    true,
    `красные проверки → отказ, а не завершение: ${JSON.stringify(res.content)}`,
  );
  assert.ok(
    execCalls.some((c) => c.args.some((a) => a.endsWith("check_gates.py"))),
    "отказ основан на реальном запуске проверок, а не на отсутствии спеки",
  );
  assert.equal(h.readState().stage, "verification", "стадия не продвинулась");
});

test("uc5s4: pipeline_check в exploration не сообщает отсутствие спеки, но проверяет reviews", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "explore-check", mode: "standard", track: "exploration" });
  plantReviews(h, { "valid.json": validReview() });

  const res = await h.runNamed("pipeline_check", {});
  const text = resultText(res);
  for (const artifact of ["intent.md", "<capability>.md"]) {
    assert.ok(
      !text.includes(artifact),
      `исследование не требует ${artifact}: ${text}`,
    );
  }

  // Отказ reviews не подменяется: невалидный отчёт по-прежнему назван.
  plantReviews(h, { "bad-report.json": invalidReview() });
  const withBad = await h.runNamed("pipeline_check", {});
  const badText = resultText(withBad);
  assert.ok(
    badText.includes("bad-report.json") && badText.includes("verdict"),
    `reviews проверяются и в исследовании: ${badText}`,
  );
});

// --- UC-1.S5: явный track=engineering — механическая часть контроллера -----
// Решение supervisor (need_decision): для нового состояния с ЯВНЫМ
// track="engineering" в standard/full после подтверждённого plan второе
// подтверждение spec не требуется; legacy-состояние без track сохраняет
// plan+spec (T4 и uc1s3 не меняются); quick без материальных согласований
// ведёт себя как прежде. Сценарий в спеке помечен «не тестируется» по смыслу
// достаточности пользовательского согласования — здесь закреплена только
// механическая часть, оценка достаточности остаётся за ревью.

test("uc1s5: явный track=engineering standard/full не требует второго подтверждения spec", async (t) => {
  for (const mode of ["standard", "full"] as const) {
    const h = setup({ hasUI: true, confirm: true });
    t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
    await h.run({ action: "init", task: `eng-${mode}`, mode, track: "engineering" });
    assert.equal(h.readState().track, "engineering", `${mode}: зрелость записана явно`);

    assert.ok(!(await h.run({ action: "advance" })).isError, `${mode}: requirements→architecture свободен`);
    const approval = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
    assert.ok(!approval.isError, `${mode}: подтверждение плана: ${resultText(approval)}`);
    const plan = h.readState().approvals.plan;
    assert.equal(typeof plan, "string", `${mode}: plan подтверждён`);
    assert.equal(h.readState().approvals.spec, null, `${mode}: spec не подтверждался`);

    const advance = await h.run({ action: "advance" });
    assert.ok(
      !advance.isError,
      `${mode}: architecture→implementation при подтверждённом plan: ${resultText(advance)}`,
    );
    const st = h.readState();
    assert.equal(st.stage, "implementation", `${mode}: переход выполнен`);
    assert.equal(st.approvals.plan, plan, `${mode}: подтверждение плана сохранено`);
    assert.equal(st.approvals.spec, null, `${mode}: подтверждение spec не выдумано`);
  }
});

test("uc1s5: явный track=engineering standard без подтверждённого plan блокирует переход", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "eng-no-plan", mode: "standard", track: "engineering" });
  assert.ok(!(await h.run({ action: "advance" })).isError, "requirements→architecture свободен");

  const blocked = await h.run({ action: "advance" });
  assert.equal(
    blocked.isError,
    true,
    `без подтверждения плана переход отклонён: ${resultText(blocked)}`,
  );
  const st = h.readState();
  assert.equal(st.stage, "architecture", "стадия не продвинулась");
  assert.equal(st.approvals.plan, null, "подтверждение плана не выдумано");
});

test("uc1s5: явный track=engineering quick без согласований проходит как прежде", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "eng-quick", mode: "quick", track: "engineering" });
  for (const step of ["requirements→architecture", "architecture→implementation"]) {
    const r = await h.run({ action: "advance" });
    assert.ok(!r.isError, `${step} в quick свободен: ${resultText(r)}`);
  }
  const st = h.readState();
  assert.equal(st.stage, "implementation", "стадия implementation достигнута");
  assert.deepEqual(st.approvals, { plan: null, spec: null }, "согласования не требовались");
});

// ===========================================================================
// UC-1.S2 / D-2: содержательное подтверждение исследования
// Оракул: UC-1.S2 в spec/changes/risk-based-dev-pipeline/pipeline.md и решение
// D-2 в decisions.md: новая задача track=exploration требует непустые goal,
// boundaries и success_criteria при подтверждении плана и показывает эти
// значения пользователю в диалоге; без подтверждения approval не пишется.
// Текст подписей в диалоге спекой не зафиксирован — проверяются точные
// значения полей, а не разметка вокруг них.
// ===========================================================================

// Exploration-состояние на стадии architecture, полученное настоящими
// переходами (init → advance), а не записью файла.
async function explorationAtArchitecture(t: any, taskName: string) {
  const h = setup({ hasUI: true, confirm: true });
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  const init = await h.run({ action: "init", task: taskName, mode: "standard", track: "exploration" });
  assert.ok(!init.isError, `init exploration: ${resultText(init)}`);
  const toArch = await h.run({ action: "advance" });
  assert.ok(!toArch.isError, `requirements→architecture: ${resultText(toArch)}`);
  assert.equal(h.readState().stage, "architecture", "предусловие: стадия architecture");
  return h;
}

// Варианты «поля нет» для одного поля: отсутствует, пустая строка, пробелы.
function missingFieldVariants(
  field: "goal" | "boundaries" | "success_criteria",
): Array<[string, Record<string, string>]> {
  const present: Record<string, string> = { ...EXPLORATION_TRIO };
  delete present[field];
  const blank: Record<string, string> = { ...EXPLORATION_TRIO, [field]: "" };
  const spaces: Record<string, string> = { ...EXPLORATION_TRIO, [field]: "  \t\n " };
  return [
    ["поле отсутствует", present],
    ["пустая строка", blank],
    ["только пробелы", spaces],
  ];
}

test("uc1s2: exploration показывает точные цель, границы и критерии в реальном диалоге", async (t) => {
  const h = await explorationAtArchitecture(t, "explore-dialog");
  const dialog: { title?: string; message?: string } = {};
  h.ctx.ui.confirm = async (title: string, message: string) => {
    dialog.title = title;
    dialog.message = message;
    return true;
  };

  const res = await h.run({ action: "request_approval", kind: "plan", ...EXPLORATION_TRIO });
  assert.ok(!res.isError, `подтверждение с тремя полями: ${resultText(res)}`);
  assert.equal(typeof dialog.message, "string", "диалог подтверждения был показан");
  const message = dialog.message ?? "";
  for (const [field, value] of Object.entries(EXPLORATION_TRIO)) {
    assert.ok(
      message.includes(value),
      `${field}: точное значение «${value}» показано в диалоге: ${message}`,
    );
  }
  assert.ok(
    !/undefined|null|\[object Object\]/.test(message),
    `в диалоге нет подстановки вместо значений: ${message}`,
  );

  const st = h.readState();
  assert.equal(typeof st.approvals.plan, "string", "после согласия approval записан");
  assert.equal(st.approvals.spec, null, "полная спека в исследовании не подтверждалась");
});

test("uc1s2: exploration без goal отказывает, не показывает диалог и не пишет approval", async (t) => {
  const h = await explorationAtArchitecture(t, "explore-no-goal");
  let dialogs = 0;
  h.ctx.ui.confirm = async () => {
    dialogs++;
    return true;
  };
  for (const kind of ["plan", "plan_and_spec"] as const) {
    for (const [label, params] of missingFieldVariants("goal")) {
      const res = await h.run({ action: "request_approval", kind, ...params });
      assert.equal(res.isError, true, `${kind}/${label}: отказ обязателен: ${resultText(res)}`);
    }
  }
  assert.equal(dialogs, 0, "при неполном подтверждении диалог не показывался");
  const st = h.readState();
  assert.deepEqual(st.approvals, { plan: null, spec: null }, "ни один approval не записан");
  assert.equal(st.stage, "architecture", "стадия не продвинулась");
});

test("uc1s2: exploration без boundaries отказывает, не показывает диалог и не пишет approval", async (t) => {
  const h = await explorationAtArchitecture(t, "explore-no-boundaries");
  let dialogs = 0;
  h.ctx.ui.confirm = async () => {
    dialogs++;
    return true;
  };
  for (const kind of ["plan", "plan_and_spec"] as const) {
    for (const [label, params] of missingFieldVariants("boundaries")) {
      const res = await h.run({ action: "request_approval", kind, ...params });
      assert.equal(res.isError, true, `${kind}/${label}: отказ обязателен: ${resultText(res)}`);
    }
  }
  assert.equal(dialogs, 0, "при неполном подтверждении диалог не показывался");
  assert.deepEqual(h.readState().approvals, { plan: null, spec: null }, "ни один approval не записан");
});

test("uc1s2: exploration без success_criteria отказывает, не показывает диалог и не пишет approval", async (t) => {
  const h = await explorationAtArchitecture(t, "explore-no-criteria");
  let dialogs = 0;
  h.ctx.ui.confirm = async () => {
    dialogs++;
    return true;
  };
  for (const kind of ["plan", "plan_and_spec"] as const) {
    for (const [label, params] of missingFieldVariants("success_criteria")) {
      const res = await h.run({ action: "request_approval", kind, ...params });
      assert.equal(res.isError, true, `${kind}/${label}: отказ обязателен: ${resultText(res)}`);
    }
  }
  assert.equal(dialogs, 0, "при неполном подтверждении диалог не показывался");
  assert.deepEqual(h.readState().approvals, { plan: null, spec: null }, "ни один approval не записан");
});

test("uc1s2: exploration при отказе пользователя подтверждение не записывается", async (t) => {
  const h = await explorationAtArchitecture(t, "explore-refuse");
  let dialogs = 0;
  h.ctx.ui.confirm = async () => {
    dialogs++;
    return false;
  };

  for (const kind of ["plan", "plan_and_spec"] as const) {
    const res = await h.run({ action: "request_approval", kind, ...EXPLORATION_TRIO });
    assert.equal(res.isError, true, `${kind}: отрицательное согласие — отказ: ${resultText(res)}`);
  }
  assert.equal(dialogs, 2, "оба запроса дошли до диалога: отказ идёт от пользователя, а не от валидации");
  const st = h.readState();
  assert.deepEqual(st.approvals, { plan: null, spec: null }, "отказ пользователя не записал approval");
  assert.equal(st.stage, "architecture", "стадия не продвинулась");
});

test("uc1s2: legacy v2 без track требует текст, сохраняя общее одобрение plan+spec", async (t) => {
  const h = setup({ hasUI: true, confirm: true });
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  writeLegacyState(h, { stage: "architecture", approvals: { plan: null, spec: null } });

  const missing = await h.run({ action: "request_approval", kind: "plan_and_spec" });
  assert.ok(missing.isError, "старый вызов без текста больше не подтверждает план");
  assert.deepEqual(h.readState().approvals, { plan: null, spec: null });
  const res = await h.run({ action: "request_approval", kind: "plan_and_spec", plan: PLAN });
  assert.ok(!res.isError, `старое состояние подтверждает plan+spec одним вызовом: ${resultText(res)}`);
  const st = h.readState();
  assert.equal(typeof st.approvals.plan, "string", "plan подтверждён");
  assert.equal(typeof st.approvals.spec, "string", "spec подтверждён прежним вызовом");
  assert.equal(st.track, undefined, "чтение старого состояния не добавило признак зрелости в файл");
});

test("uc1s2: явный track=engineering подтверждает текст плана без полей исследования", async (t) => {
  const h = setup({ hasUI: true, confirm: true });
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "eng-plain", mode: "standard", track: "engineering" });
  assert.ok(!(await h.run({ action: "advance" })).isError, "requirements→architecture свободен");

  const res = await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.ok(!res.isError, `engineering не требует полей исследования: ${resultText(res)}`);
  const st = h.readState();
  assert.equal(typeof st.approvals.plan, "string", "plan подтверждён");
  assert.equal(st.approvals.spec, null, "spec не подтверждался");
});

// ===========================================================================
// UC-1.S6 / R-4: безопасный идентификатор новой задачи
// Идентификаторы с разделителями пути, пробелами и недопустимыми символами
// отклоняются без создания состояния и без перезаписи активной задачи; уже
// сохранённые состояния читаются, их task не переписывается.
// ===========================================================================

const INVALID_TASK_IDS = [
  "../escape",
  "a/b",
  "a\\b",
  "with space",
  "tab\tid",
  "a*b",
  "a?b",
  "a|b",
] as const;

test("uc1s6: init с недопустимым идентификатором отказывает без создания состояния", async (t) => {
  for (const task of INVALID_TASK_IDS) {
    const h = setup();
    t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
    assert.notEqual(
      await runOutcome(h.run({ action: "init", task, mode: "standard", track: "engineering" })),
      "ok",
      `init с идентификатором ${JSON.stringify(task)} должен отказывать`,
    );
    assert.ok(
      !existsSync(h.statePath),
      `${JSON.stringify(task)}: состояние не создано (${h.statePath})`,
    );
  }
});

test("uc1s6: недопустимый идентификатор не перезаписывает активную задачу", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  // Завершённая задача: init по ней разрешён (D9), поэтому отказ может быть
  // вызван только самим недопустимым идентификатором.
  writeGuardState(h, {
    task: "done-task",
    stage: "done",
    approvals: { plan: "2026-11-30T09:00:00Z", spec: "2026-11-30T09:30:00Z" },
  });
  const bytes = readFileSync(h.statePath, "utf8");

  for (const task of INVALID_TASK_IDS) {
    assert.notEqual(
      await runOutcome(h.run({ action: "init", task, mode: "standard", track: "engineering" })),
      "ok",
      `init с ${JSON.stringify(task)} по завершённой задаче должен отказывать`,
    );
    assert.equal(
      readFileSync(h.statePath, "utf8"),
      bytes,
      `${JSON.stringify(task)}: активное состояние не перезаписано`,
    );
    assert.notEqual(
      await runOutcome(h.run({ action: "switch", task, mode: "standard", track: "engineering" })),
      "ok",
      `switch на ${JSON.stringify(task)} должен отказывать`,
    );
    assert.equal(
      readFileSync(h.statePath, "utf8"),
      bytes,
      `${JSON.stringify(task)}: switch не перезаписал состояние`,
    );
    assert.equal(h.readState().task, "done-task", `${JSON.stringify(task)}: активная задача сохранена`);
  }

  // Контроль: тот же init по завершённой задаче с обычным идентификатором проходит.
  const replaced = await h.run({ action: "init", task: "valid-task", mode: "standard", track: "engineering" });
  assert.ok(!replaced.isError, `init обычного идентификатора по done: ${resultText(replaced)}`);
  assert.equal(h.readState().task, "valid-task", "контроль: отказ был именно из-за идентификатора");
});

test("uc1s6: обычный идентификатор создаётся, а сохранённое старое состояние читается", async (t) => {
  const fresh = setup();
  t.after(() => rmSync(fresh.cwd, { recursive: true, force: true }));
  const created = await fresh.run({ action: "init", task: "risk-task-1", mode: "standard", track: "engineering" });
  assert.ok(!created.isError, `init обычного идентификатора: ${resultText(created)}`);
  assert.equal(fresh.readState().task, "risk-task-1", "идентификатор сохранён как есть");

  // Уже сохранённое старое состояние не становится нечитаемым из-за новой проверки.
  const legacy = setup();
  t.after(() => rmSync(legacy.cwd, { recursive: true, force: true }));
  writeLegacyState(legacy, { task: "legacy-task-2" });
  const shown = await legacy.run({ action: "show" });
  assert.ok(!shown.isError, `старое состояние читается: ${resultText(shown)}`);
  assert.equal(shown.details.state.task, "legacy-task-2", "сохранённый task не изменён при чтении");
  assert.equal(legacy.readState().task, "legacy-task-2", "чтение не переписало task в файле");
});

// ===========================================================================
// UC-5.S4 / D-3: черновая спецификация исследования
// Отсутствие каталога спеки, пустой каталог и каталог только с intent.md или
// decisions.md не требуют проверки дельты; при наличии файла UC-дельты
// проверка выполняется и её отказ блокирует. Проверяются реальные вызовы
// (зарегистрированные pi.exec), а не формулировки в тексте результата.
// ===========================================================================

const isSpecCheck = (call: { args: string[] }) => call.args.some((a) => a.endsWith("spec_check.py"));
const isGateCheck = (call: { args: string[] }) => call.args.some((a) => a.endsWith("check_gates.py"));

// Подменяет pi.exec так же, как это делает хост, но с разными ответами по скрипту.
function routeExec(routes: Array<{ script: string; result: any }>) {
  const previous = pi.exec;
  pi.exec = async (cmd: string, args: string[], opts: any) => {
    execCalls.push({ cmd, args, opts });
    const hit = routes.find((r) => args.some((a) => a.endsWith(r.script)));
    return hit ? hit.result : { stdout: "", stderr: "", code: 0 };
  };
  return () => {
    pi.exec = previous;
  };
}

async function explorationAtVerification(t: any, taskName: string) {
  const h = await explorationAtArchitecture(t, taskName);
  const approval = await h.run({ action: "request_approval", kind: "plan", ...EXPLORATION_TRIO });
  assert.ok(!approval.isError, `подтверждение цели: ${resultText(approval)}`);
  for (const step of ["architecture→implementation", "implementation→verification"]) {
    const r = await h.run({ action: "advance" });
    assert.ok(!r.isError, `${step}: ${resultText(r)}`);
  }
  assert.equal(h.readState().stage, "verification", "предусловие: стадия verification");
  return h;
}

test("uc5s4: без каталога спеки завершение не запускает spec_check", async (t) => {
  const h = await explorationAtVerification(t, "explore-nospec");
  // Красный spec_check делает отсутствие вызова проверяемым: если бы он
  // запускался, завершение было бы заблокировано.
  const stop = routeExec([{ script: "spec_check.py", result: { stdout: "", stderr: "дельта не найдена", code: 1 } }]);
  const before = execCalls.length;
  let done: any;
  try {
    done = await h.run({ action: "advance" });
  } finally {
    stop();
  }
  assert.ok(!done.isError, `завершение без дельты: ${resultText(done)}`);
  assert.equal(h.readState().stage, "done", "исследование завершено");
  const calls = execCalls.slice(before);
  assert.ok(calls.some(isGateCheck), `проверки гейтов запускались: ${JSON.stringify(calls)}`);
  assert.deepEqual(
    calls.filter(isSpecCheck),
    [],
    `отсутствие каталога спеки не требует spec_check: ${JSON.stringify(calls)}`,
  );
});

test("uc5s4: пустой каталог, только intent.md и intent.md+decisions.md не требуют spec_check", async (t) => {
  for (const variant of ["пусто", "intent", "intent+decisions"] as const) {
    const h = await explorationAtVerification(t, `explore-draft-${variant === "пусто" ? "empty" : variant.replace("+", "-")}`);
    plantReviews(h, { "valid.json": validReview() });
    const specDir = join(h.cwd, "spec", "changes", h.readState().task);
    mkdirSync(specDir, { recursive: true });
    if (variant !== "пусто") writeFileSync(join(specDir, "intent.md"), "# intent\n");
    if (variant === "intent+decisions") writeFileSync(join(specDir, "decisions.md"), "# decisions\n");

    const stop = routeExec([{ script: "spec_check.py", result: { stdout: "", stderr: "дельта не найдена", code: 1 } }]);
    const before = execCalls.length;
    let res: any;
    try {
      res = await h.runNamed("pipeline_check", {});
    } finally {
      stop();
    }
    const calls = execCalls.slice(before);
    assert.deepEqual(
      calls.filter(isSpecCheck),
      [],
      `${variant}: черновая спецификация не требует spec_check: ${JSON.stringify(calls)} — ${resultText(res)}`,
    );
  }
});

test("uc5s4: черновая спецификация не блокирует завершение исследования", async (t) => {
  const h = await explorationAtVerification(t, "explore-draft-done");
  const specDir = join(h.cwd, "spec", "changes", h.readState().task);
  mkdirSync(specDir, { recursive: true });
  writeFileSync(join(specDir, "intent.md"), "# intent\n");
  writeFileSync(join(specDir, "decisions.md"), "# decisions\n");

  const stop = routeExec([{ script: "spec_check.py", result: { stdout: "", stderr: "дельта не найдена", code: 1 } }]);
  const before = execCalls.length;
  let done: any;
  try {
    done = await h.run({ action: "advance" });
  } finally {
    stop();
  }
  const calls = execCalls.slice(before);
  assert.deepEqual(
    calls.filter(isSpecCheck),
    [],
    `каталог только с intent.md и decisions.md не требует spec_check: ${JSON.stringify(calls)}`,
  );
  assert.ok(!done.isError, `черновая спецификация не блокирует done: ${resultText(done)}`);
  assert.equal(h.readState().stage, "done", "исследование завершено");
});

test("uc5s4: при файле UC-дельты pipeline_check запускает spec_check, и её отказ блокирует", async (t) => {
  const h = await explorationAtVerification(t, "explore-delta");
  plantReviews(h, { "valid.json": validReview() });
  plantSpec(h, h.readState().task);

  const stopRed = routeExec([{ script: "spec_check.py", result: { stdout: "", stderr: "дельта не соответствует правилам", code: 1 } }]);
  const before = execCalls.length;
  let red: any;
  try {
    red = await h.runNamed("pipeline_check", {});
  } finally {
    stopRed();
  }
  const redCalls = execCalls.slice(before);
  assert.ok(
    redCalls.some(isSpecCheck),
    `наличие UC-дельты запускает spec_check: ${JSON.stringify(redCalls)}`,
  );
  assert.equal(red.isError, true, `отказ spec_check блокирует pipeline_check: ${resultText(red)}`);

  const stopGreen = routeExec([{ script: "spec_check.py", result: { stdout: "spec ok", stderr: "", code: 0 } }]);
  const beforeGreen = execCalls.length;
  let green: any;
  try {
    green = await h.runNamed("pipeline_check", {});
  } finally {
    stopGreen();
  }
  assert.ok(
    execCalls.slice(beforeGreen).some(isSpecCheck),
    `зелёный прогон тоже проходит через spec_check: ${JSON.stringify(execCalls.slice(beforeGreen))}`,
  );
  assert.ok(!green.isError, `зелёная дельта не блокирует pipeline_check: ${resultText(green)}`);
});

test("uc5s4: отказ spec_check блокирует завершение исследования при наличии UC-дельты", async (t) => {
  const h = await explorationAtVerification(t, "explore-delta-done");
  plantSpec(h, h.readState().task);

  const stopRed = routeExec([{ script: "spec_check.py", result: { stdout: "", stderr: "дельта не соответствует правилам", code: 1 } }]);
  const before = execCalls.length;
  let blocked: any;
  try {
    blocked = await h.run({ action: "advance" });
  } finally {
    stopRed();
  }
  assert.ok(
    execCalls.slice(before).some(isSpecCheck),
    `наличие UC-дельты запускает spec_check при завершении: ${JSON.stringify(execCalls.slice(before))}`,
  );
  assert.equal(blocked.isError, true, `отказ дельты блокирует done: ${resultText(blocked)}`);
  assert.equal(h.readState().stage, "verification", "стадия не продвинулась");

  const stopGreen = routeExec([{ script: "spec_check.py", result: { stdout: "spec ok", stderr: "", code: 0 } }]);
  let done: any;
  try {
    done = await h.run({ action: "advance" });
  } finally {
    stopGreen();
  }
  assert.ok(!done.isError, `зелёная дельта не блокирует done: ${resultText(done)}`);
  assert.equal(h.readState().stage, "done", "исследование завершено после зелёной проверки дельты");
});

test("Scenario Gate blocks done on failed verification and checks drift", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "contract", mode: "quick", track: "engineering" });
  mkdirSync(join(h.cwd, "spec"));
  writeFileSync(join(h.cwd, "spec/scenarios.yaml"), "runner: python");
  writeFileSync(h.statePath, JSON.stringify({ ...h.readState(), stage: "verification" }));
  const original = pi.exec;
  try {
    pi.exec = async (cmd, args, opts) => args[0].endsWith("scenario.py")
      ? { code: 1, stderr: args.slice(1).join(" "), stdout: "" } : original(cmd, args, opts);
    const check = await h.runNamed("pipeline_check", {});
    assert.equal(check.details.scenarioExit, 1);
    assert.ok(check.isError);
    const advance = await h.run({ action: "advance" });
    assert.match(advance.content[0].text, /verify --change contract/);
    assert.equal(h.readState().stage, "verification");
    const run = await h.runNamed("run_scenario", { id: "SC-001" });
    assert.match(run.content[0].text, /run SC-001 --change contract/);
  } finally { pi.exec = original; }
});

test("Scenario QA before implementation, independent confirmation and lock replacement", async (t) => {
  const { createHash } = await import("node:crypto");
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "proof", mode: "standard", track: "engineering" });
  mkdirSync(join(h.cwd, "spec"));
  const lock = join(h.cwd, "spec/scenarios.lock.json");
  writeFileSync(lock, "candidate");
  await h.run({ action: "advance" });
  await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  assert.equal((await emitToolCall(toolCall("subagent", { agent: "qa" }), h.cwd))?.block, undefined);
  for (const agent of ["worker", "python-developer", "rust-developer"]) {
    assert.ok((await emitToolCall(toolCall("subagent", { tasks: [{ agent: "qa" }, { agent }] }), h.cwd))?.block);
  }
  h.setExec({code: 2, stdout: "", stderr: "нет одобрения"});
  assert.ok((await h.run({action:"advance"})).isError);
  const sha256 = createHash("sha256").update("candidate").digest("hex");
  h.setExec({code: 0, stdout: JSON.stringify({sha256}), stderr: ""});
  const confirm = h.ctx.ui.confirm;
  h.ctx.ui.confirm = async () => { writeFileSync(lock, "other"); return true; };
  assert.ok((await h.run({ action: "request_approval", kind: "scenarios" })).isError);
  assert.equal(h.readState().scenarioApproval, undefined);
  assert.match((await h.run({ action: "show" })).content[0].text, /scenarioApproval=null$/);
  h.ctx.ui.confirm = confirm;
  writeFileSync(lock, "candidate");
  const approved = await h.run({ action: "request_approval", kind: "scenarios" });
  assert.ok(!approved.isError);
  assert.equal(h.readState().scenarioApproval, sha256);
  const shown = await h.run({ action: "show" });
  assert.ok(!shown.isError);
  for (const result of [approved, shown]) {
    assert.match(result.content[0].text, /spec=null\)/);
    assert.ok(result.content[0].text.endsWith(`scenarioApproval=${sha256}`));
  }
  const edit = toolCall("edit", { path: "src/shipping.py" });
  assert.equal((await emitToolCall(edit, h.cwd))?.block, true);
  assert.ok(!(await h.run({action:"advance"})).isError);
  assert.equal(h.readState().stage,"implementation");
  assert.equal(await emitToolCall(edit, h.cwd), undefined);
});

test("edit/write wait for implementation even after approval, with spec and QA paths available", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  const call = (name: string, path: string) => emitToolCall(toolCall(name, { path }), h.cwd);
  const source = join(h.cwd, "src/shipping.py");
  mkdirSync(join(h.cwd, "tests"));
  symlinkSync("../src", join(h.cwd, "tests/alias"), "dir");
  assert.equal(await call("edit", source), undefined);
  await h.run({ action: "init", task: "shipping", mode: "standard", track: "engineering" });
  await h.run({ action: "request_approval", kind: "plan", plan: PLAN });
  for (const stage of ["requirements", "architecture"]) {
    assert.equal(h.readState().stage, stage);
    for (const name of ["edit", "write"]) {
      for (const path of [source, "src/shipping.py", "spec/../shipping.py", "tests/alias/shipping.py", ".pi/pipeline-state.json"]) {
        const denied = await call(name, path);
        assert.equal(denied?.block, true, name + " " + path);
        assert.match(denied.reason, /implementation/);
      }
      for (const path of ["spec/features/shipping.feature", join(h.cwd, "tests/scenarios/test_shipping.py")]) {
        assert.equal(await call(name, path), undefined);
      }
    }
    assert.equal(await call("read", source), undefined);
    await h.run({ action: "advance" });
  }
  assert.equal(h.readState().stage, "implementation");
  assert.equal(await call("edit", source), undefined);
  assert.equal(await call("write", source), undefined);
  writeFileSync(h.statePath, "broken");
  assert.equal((await call("write", source))?.block, true);
});

test("parallel scenarios and checks queue by project and recover after errors", async (t) => {
  const h = setup();
  const other = setup();
  const original = pi.exec;
  t.after(() => {
    pi.exec = original;
    for (const project of [h, other]) rmSync(project.cwd, { recursive: true, force: true });
  });
  for (const project of [h, other]) {
    await project.run({ action: "init", task: "shipping", mode: "standard", track: "engineering" });
  }
  const seen: string[] = [];
  let release!: () => void;
  const wait = new Promise<void>((resolve) => { release = resolve; });
  pi.exec = async (_cmd, args, opts) => {
    if (opts.cwd === h.cwd) {
      seen.push(args[2]);
      if (args[2] === "SC-001") await wait;
      if (args[2] === "SC-002") throw new Error("runner failure");
    }
    return { code: 0, stdout: args[2], stderr: "" };
  };
  const batch = Promise.all(["SC-001", "SC-002", "SC-003"].map(id => h.runNamed("get_scenario", { id })));
  const check = h.runNamed("pipeline_check", {});
  try {
    assert.ok(!(await other.runNamed("get_scenario", { id: "SC-004" })).isError);
  } finally { release(); }
  const results = await batch;
  assert.ok(!results[0].isError);
  assert.match(results[1].content[0].text, /runner failure/);
  assert.ok(!results[2].isError);
  assert.ok(!(await check).isError);
  assert.deepEqual(seen.slice(0, 3), ["SC-001", "SC-002", "SC-003"]);
  assert.ok(!existsSync(h.statePath + ".lock"));
  mkdirSync(h.statePath + ".lock");
  const conflict = await h.runNamed("run_scenario", { id: "SC-001" });
  assert.match(conflict.content[0].text, /контроллер занят/);
  assert.ok(existsSync(h.statePath + ".lock"));
});

test("TypeSpec SDK generation requires implementation, approval and the shared project lock", async (t) => {
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "api", mode: "quick", track: "engineering" });
  mkdirSync(join(h.cwd, "spec"));
  writeFileSync(join(h.cwd, "spec/scenarios.yaml"), "{runner: python, 'contracts': typespec-python-v1}");
  const output = join(h.cwd, "generated");
  const calls = execCalls.length;
  assert.ok((await h.runNamed("generate_api_client", {})).isError);
  const state = { ...h.readState(), stage: "implementation" };
  writeFileSync(h.statePath, JSON.stringify(state));
  assert.ok((await h.runNamed("generate_api_client", {})).isError);
  assert.equal(execCalls.length, calls);
  assert.ok(!existsSync(output));
  writeFileSync(h.statePath, JSON.stringify({ ...state, scenarioApproval: "a".repeat(64) }));
  mkdirSync(output);
  symlinkSync(output, join(h.cwd, "alias"));
  for (const [tool, path] of [["edit", "generated/client.py"], ["write", "alias/new.py"]]) {
    const decision = await emitToolCall(toolCall(tool, { path }), h.cwd);
    assert.ok(decision?.block, tool + " " + path);
  }
  assert.ok(!(await emitToolCall(toolCall("write", { path: "src/handler.py" }), h.cwd))?.block);
  const original = pi.exec;
  try {
    pi.exec = async (_cmd, args, opts) => {
      const owner = readFileSync(h.statePath + ".lock/owner", "utf8");
      assert.match(owner, /^[a-f0-9-]{36}$/);
      assert.deepEqual(args.slice(2), ["--change", "api", "--pi", "--lock-held", owner]);
      assert.equal(opts.cwd, h.cwd);
      return {code: args[1] === "codegen-check" ? 1 : 0, stdout: args[1], stderr: ""};
    };
    assert.equal((await h.runNamed("generate_api_client", {})).content[0].text, "codegen");
    assert.ok((await h.runNamed("check_api_client", {})).isError);
    assert.ok(!existsSync(h.statePath + ".lock"));
    assert.deepEqual(h.readState(), { ...state, scenarioApproval: "a".repeat(64) });
  } finally { pi.exec = original; }
});

test("TypeSpec approval rechecks non-lock inputs and does not hold a lock across the confirmation dialog", async (t) => {
  const { createHash } = await import("node:crypto");
  const h = setup();
  t.after(() => rmSync(h.cwd, { recursive: true, force: true }));
  await h.run({ action: "init", task: "api", mode: "quick", track: "engineering" });
  mkdirSync(join(h.cwd, "spec"));
  writeFileSync(join(h.cwd, "spec/scenarios.yaml"), "runner: python\ncontracts: typespec-python-v1\n");
  writeFileSync(join(h.cwd, "spec/scenarios.lock.json"), "candidate");
  const sha256 = createHash("sha256").update("candidate").digest("hex");
  let changed = false;
  let reviews = 0;
  let confirmCount = 0;
  let freezes = 0;
  h.ctx.ui.confirm = async () => {
    confirmCount++;
    assert.ok(!existsSync(h.statePath + ".lock"));
    changed = true; // An imported .tsp may change with the lock bytes untouched.
    return true;
  };
  const original = pi.exec;
  try {
    pi.exec = async (_cmd, args) => {
      assert.equal(args[args.indexOf("--lock-held") + 1], readFileSync(h.statePath + ".lock/owner", "utf8"));
      if (args[1] === "freeze") {
        freezes++;
        assert.deepEqual(args.slice(2, 4), ["--existing", "SC-401=подтверждено независимо"]);
      } else {
        assert.equal(args[1], "review");
        reviews++;
      }
      return changed
        ? {code: 2, stdout: "", stderr: "импорт TypeSpec изменился"}
        : {code: 0, stdout: JSON.stringify({sha256}), stderr: ""};
    };
    assert.ok((await h.runNamed("freeze_scenarios", {})).isError);
    assert.equal(await h.run({ action: "advance" }).then((res) => res.isError), undefined);
    assert.ok(!(await h.runNamed("freeze_scenarios", {existing: ["SC-401=подтверждено независимо"]})).isError);
    assert.equal(freezes, 1);
    const approved = await h.run({action: "request_approval", kind: "scenarios"});
    assert.ok(approved.isError);
    assert.match(approved.content[0].text, /импорт TypeSpec изменился/);
    assert.equal(h.readState().scenarioApproval, undefined);
    assert.equal(reviews, 2);
    assert.equal(confirmCount, 1);
    assert.ok(!existsSync(h.statePath + ".lock"));
  } finally { pi.exec = original; }
});
