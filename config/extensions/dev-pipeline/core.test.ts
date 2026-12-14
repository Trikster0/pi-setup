// Unit tests for the pure core (T1, T3-unit, T4-unit, T5, T6, T8, T10, T11-unit, T14, T15, T20, T22, T23, T24–T29) — no pi imports (R8/T12).
// Expected values come from the transition table D4, requirements R1–R4 and the
// Test Boundaries table in design.md — never from the implementation.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  initState,
  loadState,
  saveState,
  applyAdvance,
  applyApproval,
  buildCheckGatesArgs,
} from "./core.ts";
// Namespace import for the S2 seams (T6/T10/T11): a named import of a symbol the
// unmodified base does not export would fail module linking and take the whole
// 45-test baseline down with it — RED must fail only the NEW cases.
import * as core from "./core.ts";

type Mode = "quick" | "standard" | "full";
type Stage = "requirements" | "architecture" | "implementation" | "verification" | "done";

interface State {
  version: number;
  task: string;
  mode: Mode;
  // D-8: track обязателен для НОВОЙ задачи; сохранённый v2 без track — legacy.
  track?: "exploration" | "engineering";
  stage: Stage;
  created_at: string;
  updated_at: string;
  approvals: { plan: string | null; spec: string | null };
}

// Fresh state file path in a real tmpdir; parent dir already exists so the
// unit seam stays free of any directory-layout requirement (that is covered
// end-to-end by T2 in index.test.ts).
test("switch preserves active task and approvals when resuming", () => {
  const path = tmpStateFile();
  const original = baseState({ task: "first", stage: "implementation", approvals: { plan: "p", spec: "s" } });
  saveState(path, original);
  const switchTask = (core as any).switchTask;
  assert.equal(typeof switchTask, "function");
  assert.equal(switchTask(path, "second", "full", "engineering").ok, true);
  assert.equal(loadState(path)?.task, "second");
  assert.equal(loadState(path)?.approvals.plan, null);
  assert.equal(switchTask(path, "first").ok, true);
  assert.deepEqual(loadState(path), original);
});

test("switch rejects unsafe task names and missing mode without changing state", () => {
  const path = tmpStateFile();
  const initial = baseState();
  saveState(path, initial);
  assert.equal(core.switchTask(path, "../escape", "full").ok, false);
  assert.equal(core.switchTask(path, "new-task").ok, false);
  assert.deepEqual(loadState(path), initial);
});

test("review validation isolates task-prefixed reports while retaining unscoped reports", () => {
  const dir = mkdtempSync(join(tmpdir(), "dp-reviews-"));
  writeFileSync(join(dir, "first-1-review-tests.json"), "{}");
  writeFileSync(join(dir, "second-1-review-tests.json"), "{}");
  writeFileSync(join(dir, "unscoped.json"), "{}");
  assert.deepEqual(core.reviewReportIssues(dir, "second").map((r) => r.file), ["second-1-review-tests.json", "unscoped.json"]);
});

function tmpStateFile(): string {
  return join(mkdtempSync(join(tmpdir(), "dp-core-")), "pipeline-state.json");
}

// Literal state per schema R1 with overridable fields.
function baseState(over: Partial<State> = {}): State {
  return {
    version: 2,
    task: "demo-task",
    mode: "full",
    stage: "requirements",
    created_at: "2026-11-19T10:00:00Z",
    updated_at: "2026-11-19T10:00:00Z",
    approvals: { plan: null, spec: null },
    ...over,
  };
}

function at(
  stage: Stage,
  mode: Mode,
  approvals: State["approvals"] = { plan: null, spec: null },
): State {
  return baseState({ stage, mode, approvals });
}

// ---------------------------------------------------------------------------
// T1 — initState / loadState / saveState, schema R1
// ---------------------------------------------------------------------------

test("T1: initState создаёт файл состояния по схеме R1", () => {
  const path = tmpStateFile();
  const res: any = initState(path, "unit-task", "full", "engineering");
  assert.ok(res.ok, `init должен успешно создать состояние: ${res.reason}`);
  const st: any = loadState(path);
  assert.ok(st, "loadState возвращает записанное состояние");
  assert.deepEqual(st, {
    version: 2,
    task: "unit-task",
    mode: "full",
    track: "engineering",
    stage: "requirements",
    created_at: st.created_at,
    updated_at: st.updated_at,
    approvals: { plan: null, spec: null },
  });
  assert.equal(typeof st.created_at, "string");
  assert.ok(st.created_at.length > 0, "created_at задан");
  assert.equal(typeof st.updated_at, "string");
  assert.ok(st.updated_at.length > 0, "updated_at задан");
});

test("T1: повторный init при активной задаче → отказ, файл не изменён", () => {
  const path = tmpStateFile();
  initState(path, "active-task", "standard", "engineering");
  const before = readFileSync(path, "utf8");
  const res: any = initState(path, "other-task", "full", "engineering");
  assert.equal(res.ok, false, "повторный init должен отказывать");
  assert.ok(
    String(res.reason).includes("active-task"),
    `reason указывает активную задачу: ${res.reason}`,
  );
  assert.equal(readFileSync(path, "utf8"), before, "файл не изменён");
});

test("T1: init при stage=done перезаписывает состояние новой задачей", () => {
  const path = tmpStateFile();
  initState(path, "first-task", "quick", "engineering");
  const done: any = loadState(path);
  done.stage = "done";
  saveState(path, done);
  const res: any = initState(path, "second-task", "full", "engineering");
  assert.ok(res.ok, `init после done должен работать: ${res.reason}`);
  const st: any = loadState(path);
  assert.equal(st.task, "second-task");
  assert.equal(st.mode, "full");
  assert.equal(st.stage, "requirements");
  assert.deepEqual(st.approvals, { plan: null, spec: null });
});

test("T1: saveState/loadState — roundtrip произвольного состояния", () => {
  const path = tmpStateFile();
  const custom: State = {
    version: 2,
    task: "rt-task",
    mode: "standard",
    stage: "architecture",
    created_at: "2026-11-19T10:00:00Z",
    updated_at: "2026-11-19T11:00:00Z",
    approvals: { plan: "2026-11-19T10:30:00Z", spec: null },
  };
  saveState(path, custom);
  assert.deepEqual(loadState(path), custom);
});

// ---------------------------------------------------------------------------
// T4 (unit) — applyApproval
// ---------------------------------------------------------------------------

test("T4 (unit): подтверждение записывает timestamp только в целевой approval", () => {
  const state = baseState();
  const res: any = applyApproval(state, "plan", true);
  assert.ok(res.ok, `ожидался успех: ${res.reason}`);
  assert.equal(typeof res.state.approvals.plan, "string");
  assert.ok(
    !Number.isNaN(Date.parse(res.state.approvals.plan)),
    "plan — валидный timestamp",
  );
  assert.equal(res.state.approvals.spec, null, "spec не затронут");
  assert.equal(res.state.task, state.task, "прочие поля сохранены");
});

test("T4 (unit): отклонение подтверждения → approval не установлен, есть объяснение", () => {
  const state = baseState();
  const snapshot = structuredClone(state);
  const res: any = applyApproval(state, "plan", false);
  assert.ok(
    String(res.reason ?? "").length > 0,
    "результат содержит объяснение отказа",
  );
  assert.equal(state.approvals.plan, null, "approval не установлен");
  assert.deepEqual(state, snapshot, "входное состояние не мутировано");
});

test("T4 (unit): уже установленный approval не сбрасывается повторными вызовами", () => {
  const state = baseState({
    approvals: { plan: "2026-01-01T00:00:00Z", spec: null },
  });
  const again: any = applyApproval(state, "plan", true);
  assert.ok(again.ok, `повторное подтверждение — идемпотентный успех: ${again.reason}`);
  assert.equal(
    again.state.approvals.plan,
    "2026-01-01T00:00:00Z",
    "повторное подтверждение не сбрасывает timestamp",
  );
  applyApproval(state, "plan", false);
  assert.equal(
    state.approvals.plan,
    "2026-01-01T00:00:00Z",
    "отклонение не сбрасывает установленный approval",
  );
});

test("T4 (unit): spec подтверждается отдельно от plan", () => {
  const state = baseState();
  const res: any = applyApproval(state, "spec", true);
  assert.ok(res.ok, `ожидался успех: ${res.reason}`);
  assert.equal(typeof res.state.approvals.spec, "string");
  assert.ok(
    !Number.isNaN(Date.parse(res.state.approvals.spec)),
    "spec — валидный timestamp",
  );
  assert.equal(res.state.approvals.plan, null, "plan не затронут");
});

// ---------------------------------------------------------------------------
// T5 — applyAdvance, the full D4 transition table / R4
// ---------------------------------------------------------------------------

test("T5: requirements → architecture (свободно)", () => {
  const res: any = applyAdvance(at("requirements", "full"));
  assert.ok(res.ok, `свободный переход: ${res.reason}`);
  assert.equal(res.state.stage, "architecture");
});

test("T5: architecture → implementation в quick без approvals", () => {
  const res: any = applyAdvance(at("architecture", "quick"));
  assert.ok(res.ok, `quick не требует approvals: ${res.reason}`);
  assert.equal(res.state.stage, "implementation");
});

test("T5: architecture → implementation в standard без plan → отказ с перечём недостающих", () => {
  const state = at("architecture", "standard");
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state);
  assert.equal(res.ok, false, "ожидался отказ из-за недостающего plan");
  assert.ok(
    String(res.reason).includes("plan"),
    `reason перечисляет недостающий plan: ${res.reason}`,
  );
  assert.deepEqual(state, snapshot, "состояние не изменено");
});

test("T5: architecture → implementation в standard с одним plan запрещён", () => {
  const res = applyAdvance(
    at("architecture", "standard", { plan: "2026-11-19T11:00:00Z", spec: null }),
  );
  assert.ok(!res.ok);
  assert.match(res.reason, /spec/);
});

test("T5: architecture → implementation в full без spec → отказ с перечём недостающих", () => {
  const state = at("architecture", "full", {
    plan: "2026-11-19T11:00:00Z",
    spec: null,
  });
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state);
  assert.equal(res.ok, false, "ожидался отказ из-за недостающего spec");
  assert.ok(
    String(res.reason).includes("spec"),
    `reason перечисляет недостающий spec: ${res.reason}`,
  );
  assert.deepEqual(state, snapshot, "состояние не изменено");
});

test("T5: architecture → implementation в full с plan и spec", () => {
  const res: any = applyAdvance(
    at("architecture", "full", {
      plan: "2026-11-19T11:00:00Z",
      spec: "2026-11-19T11:30:00Z",
    }),
  );
  assert.ok(res.ok, `full с обоими approvals: ${res.reason}`);
  assert.equal(res.state.stage, "implementation");
});

test("T5: implementation → verification свободно, approvals не проверяются", () => {
  const res: any = applyAdvance(at("implementation", "full"));
  assert.ok(res.ok, `свободный переход: ${res.reason}`);
  assert.equal(res.state.stage, "verification");
});

test("T5: verification → done при gatesExit=0", () => {
  const res: any = applyAdvance(at("verification", "full"), 0);
  assert.ok(res.ok, `gatesExit 0: ${res.reason}`);
  assert.equal(res.state.stage, "done");
});

test("T5: verification → done без gatesExit → отказ", () => {
  const state = at("verification", "full");
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state);
  assert.equal(res.ok, false, "переход в done без результата gates запрещён");
  assert.ok(String(res.reason ?? "").length > 0, "отказ с причиной");
  assert.deepEqual(state, snapshot, "стадия остаётся verification");
});

test("T5: verification → done при gatesExit ≠ 0 → отказ с выходом проверки", () => {
  const state = at("verification", "full");
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state, 1);
  assert.equal(res.ok, false, "переход в done при незелёных gates запрещён");
  assert.ok(
    String(res.reason).includes("1"),
    `reason содержит выход проверки: ${res.reason}`,
  );
  assert.deepEqual(state, snapshot, "стадия остаётся verification");
});

test("T5: done → advance → отказ (терминальное состояние)", () => {
  const state = at("done", "full");
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state, 0);
  assert.equal(res.ok, false, "done — терминальное состояние");
  assert.ok(String(res.reason ?? "").length > 0, "отказ с причиной");
  assert.deepEqual(state, snapshot, "состояние не изменено");
});

// ---------------------------------------------------------------------------
// T14 — buildCheckGatesArgs, the check_gates.py CLI contract (regression)
// ---------------------------------------------------------------------------

// Expected argv comes from the check_gates.py argparse: `command` and `ledger` are
// positional (there is no --ledger flag); known flags are --mode/--task/--reviews.
test("T14: buildCheckGatesArgs — ledger позиционный, флага --ledger нет, порядок детерминирован", () => {
  const argv: string[] = buildCheckGatesArgs(
    "standard",
    "t14-task",
    "/repo/.pi/gates.jsonl",
    "/repo/.pi/reviews",
  );
  assert.ok(Array.isArray(argv), "возвращает массив");
  assert.deepEqual(
    argv,
    ["--mode", "standard", "--task", "t14-task", "/repo/.pi/gates.jsonl", "--reviews", "/repo/.pi/reviews"],
    "argv по CLI-контракту: --mode/--task, ledger отдельным позиционным элементом, --reviews",
  );
  assert.ok(!argv.includes("--ledger"), "флаг --ledger отсутствует: ledger позиционный");
});

// ---------------------------------------------------------------------------
// T15 — fail-closed schema validation: loadState / initState / applyAdvance
// (M1: review-arch core.ts:72, review-tests core.ts:75/150; R1 schema, D4 table)
// ---------------------------------------------------------------------------

test("T15: loadState — невалидный JSON → throw «повреждённый файл состояния»", () => {
  const path = tmpStateFile();
  writeFileSync(path, "{ this is not json");
  assert.throws(() => loadState(path), /повреждённый файл состояния/);
});

test("T15: loadState — валидный JSON неверной формы → throw (fail-closed)", () => {
  const good = baseState();
  const missingRequired = {
    version: good.version,
    task: good.task,
    stage: good.stage,
    created_at: good.created_at,
    updated_at: good.updated_at,
  };
  const damaged: Array<[string, unknown]> = [
    ["version !== 2", { ...good, version: 1 }],
    ["stage вне enum {requirements..done}", { ...good, stage: "bogus" }],
    ["отсутствуют mode/approvals", missingRequired],
  ];
  for (const [label, payload] of damaged) {
    const path = tmpStateFile();
    writeFileSync(path, JSON.stringify(payload, null, 2));
    assert.throws(
      () => loadState(path),
      /повреждённый файл состояния/,
      `${label}: loadState обязан отказывать fail-closed`,
    );
  }
});

test("T15: init поверх повреждённого файла → throw, файл не перезаписан", () => {
  const path = tmpStateFile();
  // The data-loss shape: an unknown future version marked done — the unfixed code
  // treats it as a finished task and silently replaces it with a new one.
  const damaged = `${JSON.stringify({ ...baseState(), version: 3, stage: "done" }, null, 2)}\n`;
  writeFileSync(path, damaged);
  let error: unknown;
  try {
    initState(path, "replacement-task", "full", "engineering");
  } catch (e) {
    error = e;
  }
  assert.ok(
    error,
    "init над повреждённым файлом обязан бросать (fail-closed), а не перезаписывать",
  );
  assert.equal(readFileSync(path, "utf8"), damaged, "файл байт-в-байт не изменён");
});

test("T15: applyAdvance со stage вне enum → отказ, а не ok:true со stage: undefined", () => {
  const state = baseState({ stage: "bogus" as unknown as Stage });
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state);
  assert.equal(
    res.ok,
    false,
    "недопустимый stage обязан давать отказ fail-closed, а не молчаливую запись битого файла",
  );
  assert.ok(String(res.reason ?? "").length > 0, "отказ с причиной");
  assert.deepEqual(state, snapshot, "состояние не мутировано");
});

// ---------------------------------------------------------------------------
// T20 — approvals shape fail-closed (M1b: review-tests + review-sec CONVERGED
// at core.ts:74; R1 schema "approvals: plan/spec — timestamp или null",
// D4 human-gate philosophy, tasks.md «Цикл доработки 3 (S1)»).
// Expected values come from the R1 schema, not from the implementation.
// ---------------------------------------------------------------------------

// R1: approvals declares exactly plan/spec as timestamp-or-null. A file with
// an approvals object lacking those keys is a damaged state file, never a valid one.
test("T20: loadState — approvals {} (нет ключей plan/spec) → throw «повреждённый файл состояния»", () => {
  const path = tmpStateFile();
  const payload = {
    version: 2,
    task: "t",
    stage: "architecture",
    mode: "standard",
    approvals: {},
    created_at: "2026-11-19T10:00:00Z",
    updated_at: "2026-11-19T10:00:00Z",
  };
  writeFileSync(path, JSON.stringify(payload, null, 2));
  assert.throws(
    () => loadState(path),
    /повреждённый файл состояния/,
    "approvals без ключей plan/spec — повреждённый файл, loadState обязан бросать (fail-closed)",
  );
});

// R1: plan must be a timestamp string or null — 5 is neither.
test("T20: loadState — approvals.plan не string и не null → throw «повреждённый файл состояния»", () => {
  const path = tmpStateFile();
  const payload = {
    version: 2,
    task: "t",
    stage: "architecture",
    mode: "standard",
    approvals: { plan: 5, spec: null },
    created_at: "2026-11-19T10:00:00Z",
    updated_at: "2026-11-19T10:00:00Z",
  };
  writeFileSync(path, JSON.stringify(payload, null, 2));
  assert.throws(
    () => loadState(path),
    /повреждённый файл состояния/,
    "plan=5 не является timestamp-or-null по R1 — loadState обязан бросать (fail-closed)",
  );
});

// Control: the fix must not reject the norm — a fresh init writes both keys as null.
test("T20: loadState — валидный approvals {plan:null, spec:null} → принимается", () => {
  const path = tmpStateFile();
  const payload = {
    version: 2,
    task: "t",
    stage: "requirements",
    mode: "standard",
    approvals: { plan: null, spec: null },
    created_at: "2026-11-19T10:00:00Z",
    updated_at: "2026-11-19T10:00:00Z",
  };
  writeFileSync(path, JSON.stringify(payload, null, 2));
  const st: any = loadState(path);
  assert.ok(st, "нормальная форма R1 должна проходить валидацию");
  assert.deepEqual(st.approvals, { plan: null, spec: null });
});

// Defense-in-depth: a missing approval key reads as undefined, and undefined must
// count as NOT granted at the human gate (== null), not slip through a `=== null` filter.
test("T20: applyAdvance — недостающий ключ approvals (undefined) → отказ fail-closed", () => {
  const state = baseState({
    stage: "architecture",
    mode: "standard",
    approvals: { plan: undefined, spec: null } as unknown as State["approvals"],
  });
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state);
  assert.equal(
    res.ok,
    false,
    "отсутствующий approval (undefined) обязан считаться невыполненным (== null), а не проходить по проверке !== null",
  );
  assert.ok(
    String(res.reason).includes("plan"),
    `reason перечисляет недостающий plan: ${res.reason}`,
  );
  assert.deepEqual(state, snapshot, "состояние не мутировано");
});

// ---------------------------------------------------------------------------
// T22 — schema version fail-closed (the old slice-based schema is gone; a file
// written by a previous pipeline generation must never be read as valid, or
// init would mistake it for a finished task and silently overwrite it).
// Expected values come from the STATE_VERSION constant, not the implementation.
// ---------------------------------------------------------------------------

test("T22: loadState — старый version 1 (slices/openspec) → throw «повреждённый файл состояния»", () => {
  const path = tmpStateFile();
  writeFileSync(
    path,
    JSON.stringify(
      {
        version: 1,
        task: "legacy",
        mode: "standard",
        stage: "slices",
        approvals: { plan: null, spec: null },
        slices: [],
        created_at: "2026-11-19T10:00:00Z",
        updated_at: "2026-11-19T10:00:00Z",
      },
      null,
      2,
    ),
  );
  assert.throws(
    () => loadState(path),
    /повреждённый файл состояния/,
    "файл прежней схемы обязан падать громко, а не читаться как валидное состояние",
  );
});

// ---------------------------------------------------------------------------
// T23 — prototype-stage fail-closed (F2: NEXT_STAGE[state.stage] without hasOwn
// inherits Object.prototype keys, so the `next === undefined` guard never fires).
// loadState уже использует Object.hasOwn (покрыто T15) — кейс stage:toString
// через isState не дублируется.
// ---------------------------------------------------------------------------

test("T23: applyAdvance со stage «toString» (ключ из Object.prototype) → отказ, а не ok:true", () => {
  const state = baseState({ stage: "toString" as unknown as Stage });
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state);
  assert.equal(
    res.ok,
    false,
    "прототипный ключ NEXT_STAGE — не стадия D4: отказ fail-closed, а не ok:true",
  );
  assert.ok(String(res.reason ?? "").length > 0, "отказ с причиной");
  assert.deepEqual(state, snapshot, "состояние не мутировано");
});

// ---------------------------------------------------------------------------
// T24 — mode field fail-closed (RT-M1: isState validates mode via
// Object.hasOwn(REQUIRED_APPROVALS, mode), but no test covered the missing /
// out-of-enum case — mirror of the T15-stage negative case. R1 schema
// «mode: quick|standard|full», tasks.md «Цикл доработки 4 (S1)»).
// Expected values come from the R1 schema, not from the implementation.
// ---------------------------------------------------------------------------

test("T24: loadState — state без mode / mode вне enum → throw, валидный mode:standard → принимается", () => {
  const good = baseState();

  const withoutMode: Partial<State> = { ...good };
  delete withoutMode.mode;
  const noModePath = tmpStateFile();
  writeFileSync(noModePath, JSON.stringify(withoutMode, null, 2));
  assert.throws(
    () => loadState(noModePath),
    /повреждённый файл состояния/,
    "отсутствующий mode — повреждённый файл, loadState обязан бросать (fail-closed)",
  );

  for (const badMode of ["banana", "toString"]) {
    const path = tmpStateFile();
    writeFileSync(
      path,
      JSON.stringify({ ...good, mode: badMode }, null, 2),
    );
    assert.throws(
      () => loadState(path),
      /повреждённый файл состояния/,
      `mode "${badMode}": loadState обязан отказывать fail-closed (R1 enum)`,
    );
  }

  // Control: the coverage test must not reject the norm — mode:"standard" is in the enum.
  const controlPath = tmpStateFile();
  writeFileSync(
    controlPath,
    JSON.stringify(baseState({ mode: "standard" }), null, 2),
  );
  const st: any = loadState(controlPath);
  assert.ok(st, "нормальная форма R1 должна проходить валидацию");
  assert.equal(st.mode, "standard");
});

// ---------------------------------------------------------------------------
// T25 — applyAdvance runtime mode-guard (D6 mutation m9: guard removed →
// TypeError on REQUIRED_APPROVALS[state.mode].filter instead of a Result
// refusal; tasks.md «Цикл доработки 4 (S1)»). Expected values come from the
// R1 mode enum and the D4 transition table, never from the implementation.
// ---------------------------------------------------------------------------

test("T25: applyAdvance с mode вне enum → {ok:false} с непустым reason, не TypeError", () => {
  const state = baseState({ mode: "bogus" as unknown as Mode, stage: "architecture" });
  const snapshot = structuredClone(state);
  const res: any = applyAdvance(state);
  assert.equal(
    res.ok,
    false,
    "mode вне enum обязан давать Result-отказ, а не необработанное исключение",
  );
  assert.ok(String(res.reason ?? "").length > 0, "отказ с непустой причиной");
  assert.deepEqual(state, snapshot, "входное состояние не мутировано");
});

test("T25: контроль — mode standard + полные approvals → ok:true (guard не ломает переход)", () => {
  const state = at("architecture", "standard", {
    plan: "2026-11-19T11:00:00Z",
    spec: "2026-11-19T11:30:00Z",
  });
  const res: any = applyAdvance(state);
  assert.ok(res.ok, `валидный mode с полными approvals должен проходить: ${res.reason}`);
  assert.equal(res.state.stage, "implementation");
});

// ---------------------------------------------------------------------------
// T26 — applyApproval runtime kind-guard (D6 mutation m12: guard removed →
// silent {ok:true} without recording the approval; defense-in-depth at the
// core seam — through the pi-tool seam the kind is schema-limited).
// Expected values come from the R1 approvals enum, not the implementation.
// ---------------------------------------------------------------------------

test("T26: applyApproval с kind вне enum (bogus, toString) → {ok:false}, approvals не изменены, timestamp не записан", () => {
  const state = baseState();
  const snapshot = structuredClone(state);
  for (const kind of ["bogus", "toString"]) {
    const res: any = applyApproval(state, kind as any, true);
    assert.equal(
      res.ok,
      false,
      `kind "${kind}": обязан давать Result-отказ, а не молчаливый ok:true`,
    );
    assert.ok(String(res.reason ?? "").length > 0, `kind "${kind}": отказ с причиной`);
  }
  assert.deepEqual(state, snapshot, "approvals не изменены, timestamp не записан");
});

test("T26: контроль — kind plan работает как раньше", () => {
  const state = baseState();
  const res: any = applyApproval(state, "plan", true);
  assert.ok(res.ok, `plan подтверждается: ${res.reason}`);
  assert.equal(typeof res.state.approvals.plan, "string", "timestamp записан");
  assert.equal(res.state.approvals.spec, null, "spec не затронут");
});

// ---------------------------------------------------------------------------
// T27 — initState runtime mode-guard (D6 mutation m16: guard removed → init
// accepts mode:"bogus", writes a corrupt state file, and the next loadState
// throws; the guard must refuse BEFORE creating the file).
// Expected values come from the R1 mode enum, not the implementation.
// ---------------------------------------------------------------------------

test("T27: initState с mode вне enum → {ok:false}, файл НЕ создан; контроль — валидный mode работает", () => {
  const path = tmpStateFile();
  const res: any = initState(path, "t1", "bogus" as any);
  assert.equal(
    res.ok,
    false,
    "mode вне enum обязан давать Result-отказ, а не писать битый state-файл",
  );
  assert.ok(String(res.reason ?? "").length > 0, "отказ с непустой причиной");
  assert.equal(existsSync(path), false, "файл состояния не создан");

  // Control: the guard must not block a valid mode afterwards.
  const control: any = initState(path, "t2", "standard", "engineering");
  assert.ok(control.ok, `guard не блокирует валидный mode: ${control.reason}`);
  const st: any = loadState(path);
  assert.equal(st.mode, "standard");
  assert.equal(st.task, "t2");
});

// ---------------------------------------------------------------------------
// T6 — buildRunGateArgs, the run_gate.py CLI contract (R5 / D8)
// ---------------------------------------------------------------------------

// Expected argv comes from the run_gate.py argparse (skills/dev-pipeline/scripts/
// run_gate.py): --task/--ledger/--gate/--actor, then the REMAINDER command after
// '--'. The script path and the python3 interpreter are added by execute() in
// index.ts (T7 pins that composition) and never belong to the argv builder.
test("T6: buildRunGateArgs — точный argv по CLI-контракту run_gate.py, '--' перед командой, без скрипта и интерпретатора", () => {
  const argv: unknown = core.buildRunGateArgs(
    "t6-task",
    "/repo/.pi/gates.jsonl",
    "tests",
    "qa",
    ["node", "--test", "core.test.ts"],
  );
  assert.ok(Array.isArray(argv), "возвращает массив строк");
  assert.deepEqual(
    argv,
    [
      "--task", "t6-task",
      "--ledger", "/repo/.pi/gates.jsonl",
      "--gate", "tests",
      "--actor", "qa",
      "--", "node", "--test", "core.test.ts",
    ],
    "порядок флагов: --task, --ledger, --gate, --actor, затем '--' и команда",
  );
  const list = argv as string[];
  assert.equal(list.indexOf("--"), 8, "ровно один разделитель '--' перед командой");
  assert.ok(!list.some((a) => a.endsWith(".py")), "путь к run_gate.py не входит в argv");
  assert.ok(!list.includes("python3"), "интерпретатор не входит в argv — его добавляет execute");
});

test("T6b: buildRunGateArgs — slice и счётчики идут до '--', ledger получает то, что читает check_gates.py", () => {
  const argv: unknown = core.buildRunGateArgs(
    "t6b",
    "/repo/.pi/gates.jsonl",
    "coverage",
    "worker",
    ["python3", "-m", "coverage", "report"],
    { slice: 2, passed: 3, failed: 0, skipped: 1, coverage: 96.5, note: "applicable: tests, coverage" },
  );
  assert.deepEqual(
    argv,
    [
      "--task", "t6b",
      "--ledger", "/repo/.pi/gates.jsonl",
      "--gate", "coverage",
      "--actor", "worker",
      "--slice", "2",
      "--passed", "3",
      "--failed", "0",
      "--skipped", "1",
      "--coverage", "96.5",
      "--note", "applicable: tests, coverage",
      "--", "python3", "-m", "coverage", "report",
    ],
    "флаги run_gate.py: slice/counters/coverage/note перед разделителем",
  );
  const bare = core.buildRunGateArgs("t6b", "/l", "tests", "qa", ["true"], { slice: 0 }) as string[];
  assert.deepEqual(bare, ["--task", "t6b", "--ledger", "/l", "--gate", "tests", "--actor", "qa", "--slice", "0", "--", "true"]);
  const undefinedDetails = core.buildRunGateArgs("t6b", "/l", "tests", "qa", ["true"], { slice: undefined, coverage: undefined }) as string[];
  assert.deepEqual(undefinedDetails, ["--task", "t6b", "--ledger", "/l", "--gate", "tests", "--actor", "qa", "--", "true"], "undefined не превращается в флаг");
});

// ---------------------------------------------------------------------------
// T10 — validateReviewReport, the review-contract (R7)
// ---------------------------------------------------------------------------

// Fixtures per references/review-contract.md — the contract fixes the field
// names, hex lengths, severity set and verdict set; nothing here comes from
// the implementation.
const HEX40 = "0123456789abcdef0123456789abcdef01234567";
const HEX64 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";

function validReviewReport(): any {
  return {
    reviewer: "review-arch",
    base_commit: HEX40,
    diff_sha256: HEX64,
    summary_for_user: "Импорт теряет строки; исправить парсер.",
    findings: [
      { ...finding("critical", "src/a.ts:1", "data loss"), evidence: [{ file: "src/a.ts:1", quote: "slice()" }] },
      { ...finding("major", "src/b.ts:2", "bug"), evidence: [{ cmd: "pytest -q", output: "1 failed" }] },
      finding("minor", "src/c.ts:3", "improvement"),
      finding("nit", "src/d.ts:4", "style"),
    ],
    unverified: [],
    verdict: "approve",
  };
}

/** One contract-complete finding; `minor`/`nit` may omit evidence. */
function finding(severity: string, file: string, issue: string): any {
  return {
    severity,
    file,
    issue,
    what_happens: "Пользователь видит неполный отчёт без ошибки.",
    impact: severity === "nit" ? "none: readability only" : "Теряются данные при импорте.",
    evidence: [],
  };
}

// Call the seam and assert the documented return shape { issues: string[] }.
function issuesOf(data: unknown): string[] {
  const res: unknown = core.validateReviewReport(data);
  assert.ok(res && typeof res === "object", "validateReviewReport возвращает объект {issues}");
  const issues = (res as { issues?: unknown }).issues;
  assert.ok(Array.isArray(issues), "issues — массив");
  for (const issue of issues) {
    assert.equal(typeof issue, "string", `каждая issue — строка: ${JSON.stringify(issue)}`);
  }
  return issues as string[];
}

test("T10: валидный отчёт (все severity + approve) → issues пуст; request_changes тоже валиден", () => {
  assert.deepEqual(issuesOf(validReviewReport()), [], "контрактный отчёт без замечаний");
  const changes = validReviewReport();
  changes.verdict = "request_changes";
  assert.deepEqual(issuesOf(changes), [], "request_changes — второй валидный verdict по контракту");
});

test("T10: пропуск каждого обязательного поля → issues, называющие поле; пустой объект → issues", () => {
  for (const field of ["reviewer", "base_commit", "diff_sha256", "summary_for_user", "findings", "unverified", "verdict"]) {
    const report = validReviewReport();
    delete report[field];
    const issues = issuesOf(report);
    assert.ok(issues.length > 0, `без ${field} issues обязаны быть непустыми`);
    assert.ok(
      issues.some((i) => i.includes(field)),
      `${field}: хотя бы одна issue называет отсутствующее поле: ${JSON.stringify(issues)}`,
    );
  }
  assert.ok(issuesOf({}).length > 0, "пустой объект — не отчёт");
});

test("T10: severity вне critical|major|minor|nit и verdict вне approve|request_changes → issues", () => {
  const badSeverity = validReviewReport();
  badSeverity.findings[0].severity = "blocker";
  assert.ok(issuesOf(badSeverity).length > 0, "severity=blocker вне контракта → issues");
  const badVerdict = validReviewReport();
  badVerdict.verdict = "lgtm";
  assert.ok(issuesOf(badVerdict).length > 0, "verdict=lgtm вне контракта → issues");
});

test("T10: base_commit не 40-hex, diff_sha256 не 64-hex → issues, называющие поле", () => {
  const cases: Array<[string, unknown[]]> = [
    ["base_commit", [HEX40.slice(0, 39), `${HEX40}0`, `${HEX40.slice(0, 39)}z`, 42]],
    ["diff_sha256", [HEX64.slice(0, 63), `${HEX64}0`, `${HEX64.slice(0, 63)}z`, 42]],
  ];
  for (const [field, badValues] of cases) {
    for (const bad of badValues) {
      const report = validReviewReport();
      report[field] = bad;
      const issues = issuesOf(report);
      assert.ok(issues.length > 0, `${field}=${JSON.stringify(bad)} → issues`);
      assert.ok(
        issues.some((i) => i.includes(field)),
        `${field}=${JSON.stringify(bad)}: issue называет поле: ${JSON.stringify(issues)}`,
      );
    }
  }
});

test("T10: findings не массив / элемент без file или issue → issues", () => {
  const badFindings: unknown[] = [
    "nope",
    5,
    null,
    [null],
    [{}],
    [{ severity: "major", issue: "only issue" }],
    [{ severity: "major", file: "f.ts:1" }],
  ];
  for (const findings of badFindings) {
    const report = validReviewReport();
    report.findings = findings;
    const issues = issuesOf(report);
    assert.ok(issues.length > 0, `findings=${JSON.stringify(findings)} → issues`);
  }
});

test("T10: блокирующий finding без объяснения или без доказательства → issues, называющие поле", () => {
  for (const field of ["what_happens", "impact"]) {
    const report = validReviewReport();
    delete report.findings[0][field];
    assert.ok(
      issuesOf(report).some((i) => i.includes(field)),
      `critical без ${field}: issue называет поле`,
    );
  }
  const noEvidence = validReviewReport();
  noEvidence.findings[0].evidence = [];
  assert.ok(
    issuesOf(noEvidence).some((i) => i.includes("evidence")),
    "critical без evidence → issue (перенеси в unverified)",
  );
  const minorNoEvidence = validReviewReport();
  minorNoEvidence.findings[2].evidence = [];
  assert.deepEqual(issuesOf(minorNoEvidence), [], "minor без evidence допустим контрактом");
  const badUnverified = validReviewReport();
  badUnverified.unverified = "none";
  assert.ok(
    issuesOf(badUnverified).some((i) => i.includes("unverified")),
    "unverified не массив → issue",
  );
});

test("T10: невалидный/примитивный вход (null, число, строка, bool, массив) → issues, без throw", () => {
  for (const bad of [null, 42, "review-report", true, [], [1, 2]]) {
    const issues = issuesOf(bad);
    assert.ok(issues.length > 0, `${JSON.stringify(bad)} → issues`);
  }
});

// ---------------------------------------------------------------------------
// T8 — decideDispatch, the Transition Guard decision table (R6 / D5 / R9)
// Expected values come from R6/R9 in spec.md and the D5 matrix — never from the
// implementation under test. Return form fixed by the test: { block, reason? }.
// ---------------------------------------------------------------------------

type Dispatch = { block: boolean; reason?: string };

function decide(state: State | null, toolName: string, input: unknown): Dispatch {
  const fn = (core as any).decideDispatch;
  assert.equal(typeof fn, "function", "core.decideDispatch должна существовать (S3: R6/R9)");
  return fn(state, toolName, input);
}

function assertBlocked(d: Dispatch, agent: string, label: string): void {
  assert.equal(d.block, true, `${label}: ожидался block:true, получено ${JSON.stringify(d)}`);
  const reason = String(d.reason ?? "");
  assert.ok(reason.length > 0, `${label}: reason непустой`);
  assert.ok(reason.includes(agent), `${label}: reason называет нарушителя "${agent}": ${reason}`);
}

function assertAllowed(d: Dispatch, label: string): void {
  assert.equal(d.block, false, `${label}: ожидался block:false, получено ${JSON.stringify(d)}`);
}

const APPROVED_FULL = {
  plan: "2026-11-19T11:00:00Z",
  spec: "2026-11-19T11:30:00Z",
};

test("T8: subagent worker на стадии architecture при полных approvals → block, reason называет стадию и агента", () => {
  const state = at("architecture", "standard", APPROVED_FULL);
  const d = decide(state, "subagent", { agent: "worker" });
  assertBlocked(d, "worker", "стадия architecture");
  assert.ok(
    /стад/i.test(String(d.reason)),
    `reason называет нарушенное условие (стадия): ${d.reason}`,
  );
});

test("T8: subagent qa на stage=implementation без approvals → block, reason называет незакрытый гейт", () => {
  const state = at("implementation", "standard");
  const d = decide(state, "subagent", { agent: "qa" });
  assertBlocked(d, "qa", "неполные approvals");
  assert.ok(
    /approv|plan|подтвержд/i.test(String(d.reason)),
    `reason называет незакрытый гейт (approvals): ${d.reason}`,
  );
});

test("T8: fan-out tasks[] с нарушителем worker → блокируется весь вызов, reason называет worker", () => {
  const state = at("requirements", "standard");
  // R6 (spec) lists the top-level input.tasks[]; the S3 brief additionally lists
  // the args-nested location — any violator anywhere blocks the whole call.
  const shapes: Array<[string, unknown]> = [
    ["tasks[]", { tasks: [{ agent: "architect" }, { agent: "worker" }] }],
    ["args.tasks[]", { args: { tasks: [{ agent: "architect" }, { agent: "worker" }] } }],
  ];
  for (const [label, input] of shapes) {
    assertBlocked(decide(state, "subagent", input), "worker", label);
  }
});

test("T8: цепочка chain[] и chain[].parallel[] (в т.ч. через args) — нарушитель блокирует вызов", () => {
  const state = at("architecture", "standard");
  const shapes: Array<[string, unknown, string]> = [
    ["chain[].agent", { chain: [{ agent: "reviewer" }, { agent: "qa" }] }, "qa"],
    ["args.chain[].agent", { args: { chain: [{ agent: "reviewer" }, { agent: "qa" }] } }, "qa"],
    [
      "chain[].parallel[].agent",
      { chain: [{ parallel: [{ agent: "architect" }, { agent: "worker" }] }] },
      "worker",
    ],
    [
      "args.chain[].parallel[].agent",
      { args: { chain: [{ parallel: [{ agent: "architect" }, { agent: "worker" }] }] } },
      "worker",
    ],
  ];
  for (const [label, input, agent] of shapes) {
    assertBlocked(decide(state, "subagent", input), agent, label);
  }
});

test("T8: management-вызов (input.action задан) при активной задаче → allow", () => {
  const state = at("requirements", "standard");
  assertAllowed(decide(state, "subagent", { action: "status", agent: "worker" }), "action-set");
});

test("T8: reviewer/scout/architect при запрете → allow", () => {
  const state = at("requirements", "standard");
  for (const agent of ["reviewer", "scout", "architect"]) {
    assertAllowed(decide(state, "subagent", { agent }), agent);
  }
});

test("T8: нет состояния (null) и mode=quick → allow", () => {
  assertAllowed(decide(null, "subagent", { agent: "worker" }), "state=null");
  assertAllowed(
    decide(at("requirements", "quick"), "subagent", { agent: "worker" }),
    "quick",
  );
});

test("T8: subagent_launch agent=worker/qa при незакрытых гейтах → block, reason называет агента", () => {
  const state = at("implementation", "standard");
  for (const agent of ["worker", "qa"]) {
    const d = decide(state, "subagent_launch", {
      workflowRunId: "wr-1",
      key: "child-1",
      agent,
    });
    assertBlocked(d, agent, "subagent_launch");
  }
});

test("T8: subagent_launch без agent и с architect → allow", () => {
  const state = at("implementation", "standard");
  assertAllowed(
    decide(state, "subagent_launch", { workflowRunId: "wr-1", key: "child-1" }),
    "без agent",
  );
  assertAllowed(
    decide(state, "subagent_launch", {
      workflowRunId: "wr-1",
      key: "child-2",
      agent: "architect",
    }),
    "architect",
  );
});

test("T8: прочие инструменты → allow даже при активной задаче", () => {
  const state = at("requirements", "standard");
  assertAllowed(decide(state, "bash", { command: "ls" }), "bash");
});

// ---------------------------------------------------------------------------
// T11 (unit) — checkOpenSpecArtifacts, the full-mode artifact seam (R7)
// ---------------------------------------------------------------------------

// R7: for mode=full the controller requires spec/changes/<task>/intent.md plus at
// least one capability delta relative to cwd; the seam returns the missing paths.

test("T11 (unit): checkSpecArtifacts — intent.md и дельта на месте → пустой список; недостающие перечислены", () => {
  const cwd = mkdtempSync(join(tmpdir(), "dp-art-"));
  const dir = join(cwd, "spec", "changes", "art-task");
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, "intent.md"), "# Зачем\n");
  writeFileSync(join(dir, "billing.md"), "## ADDED UC-1 Оплата\n");

  const none: unknown = core.checkSpecArtifacts(cwd, "art-task");
  assert.ok(Array.isArray(none), "полный набор → массив (список)");
  assert.deepEqual(none, [], "intent.md и дельта на месте → пустой список");

  rmSync(join(dir, "billing.md"));
  const missing: unknown = core.checkSpecArtifacts(cwd, "art-task");
  assert.ok(Array.isArray(missing), "недостающие → массив (список)");
  assert.ok(
    (missing as string[]).some((f) => f.includes("<capability>.md")),
    `отсутствующая дельта перечислена: ${JSON.stringify(missing)}`,
  );

  const all: unknown = core.checkSpecArtifacts(cwd, "ghost-task");
  const list = all as string[];
  assert.ok(Array.isArray(all), "каталога изменения нет → список");
  assert.ok(
    list.some((x) => String(x).includes("intent.md")),
    `intent.md перечислен как недостающий: ${JSON.stringify(all)}`,
  );
});

// ---------------------------------------------------------------------------
// T28/T29 — D6 mutation-gap tests (S2+S3): the two decideDispatch holes the
// targeted analysis left alive. Expectations from R6/M1b and the D5 matrix,
// never from the implementation.
// ---------------------------------------------------------------------------

test("T28: отсутствующий ключ approvals (plan) ≠ выданное подтверждение → block; оба ключа выставлены → allow", () => {
  // R6/M1b (как T20 для applyAdvance): ключ plan в объекте approvals ОТСУТСТВУЕТ,
  // а не равен null — отсутствие не считается выданным подтверждением.
  const noPlanKey = at(
    "implementation",
    "standard",
    { spec: null } as unknown as State["approvals"],
  );
  assertBlocked(
    decide(noPlanKey, "subagent", { agent: "worker" }),
    "worker",
    "ключ plan отсутствует",
  );

  const bothGranted = at("implementation", "standard", APPROVED_FULL);
  assertAllowed(
    decide(bothGranted, "subagent", { agent: "worker" }),
    "оба ключа выставлены",
  );
});

test("T29: не-гейтованный инструмент (bash) с полем agent не блокируется; тот же state на subagent → block", () => {
  const state = at("implementation", "standard"); // approvals пустые {plan:null, spec:null}
  // Поле agent есть, но bash вне GUARDED_TOOLS — вызов не является диспатчем (D5).
  assertAllowed(decide(state, "bash", { agent: "worker" }), "bash с agent");
  // Позитивный контроль: тот же state, гейтованный инструмент → block.
  assertBlocked(
    decide(state, "subagent", { agent: "worker" }),
    "worker",
    "позитивный контроль subagent",
  );
});
