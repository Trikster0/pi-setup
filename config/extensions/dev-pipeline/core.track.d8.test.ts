// Regression tests for D-8 / R-5 / UC-1.S7 and the legacy clause of UC-1.S3.
// Expected values come from spec/changes/risk-based-dev-pipeline/{pipeline.md,decisions.md}
// and spec/rules.md R-5/R-1 — never from the implementation.
// Namespace import: a symbol the fix adds must not break module linking for the
// legacy cases below, and RED must fail only the new expectations.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import * as core from "./core.ts";

const STAMP = "2026-01-01T00:00:00.000Z";

/** Fresh `.pi/pipeline-state.json` path; the parent directory is real. */
function statePath(): string {
  const cwd = mkdtempSync(join(tmpdir(), "dp-d8-core-"));
  mkdirSync(join(cwd, ".pi"), { recursive: true });
  return join(cwd, ".pi", "pipeline-state.json");
}

/** R-1 / UC-1.S3 oracle: a valid version-2 state written before `track` existed. */
function legacyState(over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    version: 2,
    task: "legacy-task",
    mode: "standard",
    stage: "architecture",
    created_at: STAMP,
    updated_at: STAMP,
    approvals: { plan: STAMP, spec: null },
    ...over,
  };
}

function writeLegacy(path: string, state: Record<string, unknown>): void {
  writeFileSync(path, `${JSON.stringify(state, null, 2)}\n`);
}

// --- UC-1.S7: creating a new task requires an explicit maturity -------------

test("uc1s7: initState без track отказывает и не создаёт файл состояния", () => {
  const path = statePath();
  const result = core.initState(path, "new-task", "quick");
  assert.equal(result.ok, false, `новая задача без track должна быть отклонена: ${JSON.stringify(result)}`);
  assert.ok(
    !result.ok && typeof result.reason === "string" && result.reason.length > 0,
    "отказ обязан объяснить причину",
  );
  assert.equal(existsSync(path), false, `файл состояния не должен появиться: ${path}`);
});

test("uc1s7: initState с явным track сохраняет зрелость (контроль)", () => {
  const path = statePath();
  const result = core.initState(path, "new-task", "quick", "engineering");
  assert.ok(result.ok, `явный track должен приниматься: ${JSON.stringify(result)}`);
  assert.equal(result.ok && result.state.track, "engineering", "зрелость сохранена в состоянии");
  const onDisk = JSON.parse(readFileSync(path, "utf8"));
  assert.equal(onDisk.track, "engineering", "зрелость сохранена в файле состояния");
  assert.equal(onDisk.mode, "quick", "риск и зрелость независимы");
});

test("uc1s7: неизвестная зрелость отклоняется без создания файла", () => {
  const path = statePath();
  const result = core.initState(path, "new-task", "quick", "unknown" as unknown as core.Track);
  assert.equal(result.ok, false, "зрелость вне exploration|engineering недопустима");
  assert.equal(existsSync(path), false, `файл состояния не должен появиться: ${path}`);
});

test("uc1s7: switchTask на новую задачу без track отказывает и не меняет активный файл", () => {
  const path = statePath();
  const started = core.initState(path, "active-task", "quick", "engineering");
  assert.ok(started.ok, `подготовка: активная задача с track: ${JSON.stringify(started)}`);
  const before = readFileSync(path, "utf8");

  const result = core.switchTask(path, "brand-new-task", "quick");
  assert.equal(result.ok, false, `переключение на новую задачу без track должно быть отклонено: ${JSON.stringify(result)}`);
  assert.ok(
    !result.ok && typeof result.reason === "string" && result.reason.length > 0,
    "отказ обязан объяснить причину",
  );
  assert.equal(readFileSync(path, "utf8"), before, "активное состояние не изменено");
});

test("uc1s7: switchTask на новую задачу с track создаёт её (контроль)", () => {
  const path = statePath();
  const started = core.initState(path, "active-task", "quick", "engineering");
  assert.ok(started.ok, `подготовка: активная задача: ${JSON.stringify(started)}`);

  const result = core.switchTask(path, "brand-new-task", "full", "exploration");
  assert.ok(result.ok, `явный track должен приниматься: ${JSON.stringify(result)}`);
  assert.equal(result.ok && result.state.task, "brand-new-task", "активная задача переключена");
  assert.equal(result.ok && result.state.track, "exploration", "зрелость новой задачи сохранена");
  assert.equal(result.ok && result.state.mode, "full", "риск новой задачи сохранён независимо");
});

// --- UC-1.S3 / R-1: an existing v2 state without track stays usable ---------

test("uc1s3: состояние v2 без track читается без изменения файла и approvals", () => {
  const path = statePath();
  writeLegacy(path, legacyState());
  const before = readFileSync(path, "utf8");

  const state = core.loadState(path);
  assert.ok(state, "действительное состояние v2 обязано читаться");
  assert.equal(state.task, "legacy-task", "задача сохранена");
  assert.equal(state.stage, "architecture", "стадия сохранена");
  assert.deepEqual(state.approvals, { plan: STAMP, spec: null }, "подтверждения сохранены");
  assert.equal(readFileSync(path, "utf8"), before, "чтение не переписывает файл состояния");
});

test("uc1s3: сохранённая legacy-задача восстанавливается без track и с прежними approvals", () => {
  const path = statePath();
  writeLegacy(path, legacyState());

  const away = core.switchTask(path, "other-task", "quick", "engineering");
  assert.ok(away.ok, `подготовка: уход на другую задачу: ${JSON.stringify(away)}`);

  const back = core.switchTask(path, "legacy-task");
  assert.ok(back.ok, `восстановление существующей задачи не требует track: ${JSON.stringify(back)}`);
  assert.equal(back.ok && back.state.task, "legacy-task", "восстановлена прежняя задача");
  assert.deepEqual(
    back.ok && back.state.approvals,
    { plan: STAMP, spec: null },
    "прежние подтверждения сохранены при восстановлении",
  );
});
