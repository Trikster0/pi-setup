// Thin pi binding for the dev-pipeline controller (D1): one tool, no logic of its own.
// Runtime imports: CONFIG_DIR_NAME + withFileMutationQueue (pi), Type (typebox),
// StringEnum (pi-ai). Everything else is a type import or a node builtin.
import { createHash, randomUUID } from "node:crypto";
import { join, relative, resolve, sep } from "node:path";
import { readFileSync, existsSync, lstatSync, mkdirSync, readdirSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { StringEnum } from "@earendil-works/pi-ai";
import * as piSdk from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";
import { confirmPlan } from "./plan-dialog.ts";

import {
  PLAN_STATE_VERSION,
  applyAdvance,
  applyApproval,
  buildCheckGatesArgs,
  buildRunGateArgs,
  checkSpecArtifacts,
  decideDispatch,
  initState,
  loadState,
  reviewReportIssues,
  saveState,
  switchTask,
  type ApprovalKind,
  type Mode,
  type Result,
  type State,
  type Track,
} from "./core.ts";

const { CONFIG_DIR_NAME } = piSdk;

// Cross-process fail-closed lock. A stale lock after a crash requires manual inspection;
// it is never removed automatically while a gate might still be running.
async function withDiskLock<T>(statePath: string, fn: (owner: string) => Promise<T>): Promise<T> {
  const lock = `${statePath}.lock`;
  mkdirSync(join(statePath, ".."), { recursive: true });
  try { mkdirSync(lock); } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "EEXIST") {
      throw new Error(`контроллер занят или осталась блокировка ${lock}; проверь активные процессы`);
    }
    throw error;
  }
  try {
    const owner = randomUUID();
    writeFileSync(join(lock, "owner"), owner, { flag: "wx", mode: 0o600 });
    return await fn(owner);
  } finally { rmSync(lock, { recursive: true }); }
}

type MutationQueue = <T>(filePath: string, fn: () => Promise<T>) => Promise<T>;

// Hosts without the SDK queue still need per-project serialization. A failed
// operation rejects its caller, but must not poison the next operation.
const pending = new Map<string, Promise<void>>();
const localQueue: MutationQueue = async (path, fn) => {
  const result = (pending.get(path) ?? Promise.resolve()).then(fn);
  const tail = result.then(() => {}, () => {});
  pending.set(path, tail);
  try { return await result; }
  finally { if (pending.get(path) === tail) pending.delete(path); }
};

const runQueued: MutationQueue =
  (piSdk as { withFileMutationQueue?: MutationQueue }).withFileMutationQueue ?? localQueue;

// Even trace readers can publish reports. Queue all controller operations before
// taking the on-disk lock, which still rejects competing processes.
function exclusive<T>(statePath: string, fn: (owner: string) => Promise<T>): Promise<T> {
  return runQueued(statePath, () => withDiskLock(statePath, fn));
}

// Scripts are reused as is (D8): resolved from this file, never re-implemented.
const CHECK_GATES = fileURLToPath(
  new URL("../../skills/dev-pipeline/scripts/check_gates.py", import.meta.url),
);
const RUN_GATE = fileURLToPath(
  new URL("../../skills/dev-pipeline/scripts/run_gate.py", import.meta.url),
);
// Structural spec validation is a separate script: check_gates.py owns the ledger, this owns
// the declarative spec. Both must be green before `done`.
const SPEC_CHECK = fileURLToPath(
  new URL("../../skills/dev-pipeline/scripts/spec_check.py", import.meta.url),
);

const SCENARIO = fileURLToPath(new URL("../../skills/dev-pipeline/scripts/scenario.py", import.meta.url));
const SCENARIO_TOOLS = {
  validate_spec: ["validate", "Проверить Gherkin, связи с UC, REQ и INV"],
  list_scenarios: ["list", "Показать сценарии проекта"],
  get_scenario: ["get", "Получить контракт SC-n"],
  generate_scenario_test: ["generate", "Показать заготовки шагов QA для SC-n без изменения файлов"],
  run_scenario: ["run", "Запустить SC-n с записью трассы"],
  get_scenario_trace: ["trace", "Прочитать фактическую трассу SC-n"],
  analyze_impact: ["impact", "Подобрать сценарии для локальной перепроверки"],
  check_spec_drift: ["drift", "Сверить результаты с текущими входными данными"],
  get_scenario_code: ["code", "Показать наблюдавшиеся функции SC-n"],
  generate_regression_test: ["regression", "Подготовить теги BUG-n и шаги для подтверждения дефекта SC-n"],
  verify_acceptance: ["verify", "Запустить все сценарии с проверкой контракта и инвариантов"],
  freeze_scenarios: ["freeze", "Зафиксировать критерии и доказательства QA на стадии architecture, не одобряя их"],
  generate_api_client: ["codegen", "Записать одобренный TypeSpec SDK только на стадии implementation; не генерирует шаги тестов"],
  check_api_client: ["codegen-check", "Сверить TypeSpec SDK с одобренной чистой сборкой без изменения файлов"],
} as const;

// Only allow paths inside the project's preparation directories. A missing
// suffix is normal for write, but an existing symlink can point into source.
function isPreparationPath(cwd: string, path: unknown): boolean {
  if (typeof path !== "string") return false;
  const parts = relative(cwd, resolve(cwd, path)).split(sep);
  if (parts.length < 2 || !["spec", "tests"].includes(parts[0])) return false;
  let current = cwd;
  for (const part of parts) {
    current = join(current, part);
    if (lstatSync(current, { throwIfNoEntry: false })?.isSymbolicLink()) return false;
  }
  return true;
}

function scenarioEnabled(cwd: string): boolean {
  return ["scenarios.yaml", "scenarios.lock.json", "features"].some((name) =>
    existsSync(join(cwd, "spec", name)));
}

function readIfPresent(path: string): string {
  try {
    return readFileSync(path, "utf8");
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return "";
    throw error;
  }
}

// The CLI parses and validates the real profile. The write guard also recognizes
// a lock from which a profile was removed, so deleting the YAML key cannot relax it.
function apiProfile(cwd: string): boolean {
  const config = readIfPresent(join(cwd, "spec", "scenarios.yaml"));
  const lock = readIfPresent(join(cwd, "spec", "scenarios.lock.json"));
  return /(?:^|[\s{,?])["']?contracts["']?\s*:/m.test(config) || /"api"\s*:/.test(lock);
}

function isGeneratedPath(cwd: string, input: unknown): boolean {
  if (typeof input !== "string") return false;
  const path = resolve(cwd, input);
  const target = join(cwd, "generated");
  const within = (value: string, root: string) => value === root || value.startsWith(root + sep);
  if (within(path, target)) return true;
  // Resolve the nearest extant ancestor to cover writes to new files via a link.
  let current = path;
  for (;;) {
    try {
      return within(resolve(realpathSync(current), relative(current, path)), join(realpathSync(cwd), "generated"));
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
      const parent = resolve(current, "..");
      if (parent === current) return false;
      current = parent;
    }
  }
}

function scenarioArgs(action: string, task: string, owner: string, extra: string[] = []): string[] {
  return [SCENARIO, action, ...extra, "--change", task, "--pi", "--lock-held", owner];
}

function scenarioPython(): string {
  return process.env.PI_SCENARIO_PYTHON || "python3";
}

const PLAN_MAX_LENGTH = 4000;
const PLAN_MAX_LINES = 40;
const UNSAFE_PLAN_TEXT = /[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}\p{Default_Ignorable_Code_Point}]/u;

// gatesExit is deliberately absent (R4): only the real check_gates.py exit code decides.
const StateParams = Type.Object({
  action: StringEnum(["init", "show", "switch", "request_approval", "advance"] as const),
  task: Type.Optional(Type.String({ description: "Задача (init): идентификатор изменения, каталог spec/changes/<task>" })),
  mode: Type.Optional(StringEnum(["quick", "standard", "full"] as const)),
  track: Type.Optional(StringEnum(["exploration", "engineering"] as const)),
  kind: Type.Optional(StringEnum(["plan_and_spec", "plan", "spec", "scenarios"] as const)),
  plan: Type.Optional(Type.String({
    maxLength: PLAN_MAX_LENGTH,
    description: "Полный текст плана для plan / plan_and_spec (engineering и прежние задачи). " +
      `Показывается целиком в диалоге: до ${PLAN_MAX_LENGTH} знаков и ${PLAN_MAX_LINES} строк (LF, без управляющих символов).`,
  })),
  goal: Type.Optional(Type.String({ description: "Цель исследования для подтверждения плана" })),
  boundaries: Type.Optional(Type.String({ description: "Границы исследования для подтверждения плана" })),
  success_criteria: Type.Optional(Type.String({ description: "Критерии успеха исследования для подтверждения плана" })),
});

// R5: task and ledger are deliberately absent — the task comes from the active state file
// and the ledger path from the project, so the LLM cannot label a run it did not make.
const GateParams = Type.Object({
  gate: Type.String({ description: "Стабильное имя гейта, например tests | ruff | coverage" }),
  actor: StringEnum(["worker", "qa", "lead"] as const),
  command: Type.Array(Type.String(), {
    description: "Команда, которая реально запускается и пишется в ledger (после '--')",
  }),
  slice: Type.Optional(
    Type.Integer({
      minimum: 0,
      description: "Номер единицы работы (UC) в порядке изменения; 0 — проверка по всей задаче",
    }),
  ),
  passed: Type.Optional(Type.Integer({ minimum: 0, description: "Сколько тестов прошло" })),
  failed: Type.Optional(Type.Integer({ minimum: 0, description: "Сколько тестов упало" })),
  skipped: Type.Optional(Type.Integer({ minimum: 0 })),
  coverage: Type.Optional(
    Type.Number({ minimum: 0, maximum: 100, description: "Итоговое покрытие, процент" }),
  ),
  note: Type.Optional(
    Type.String({ description: "Заметка ledger: для scope — список `applicable: <гейты>`" }),
  ),
});

// R7: mode and task come from the active state; there is nothing to pass from the LLM.
const CheckParams = Type.Object({});

interface ToolResult {
  content: { type: "text"; text: string }[];
  details: Record<string, unknown>;
  isError?: boolean;
}

function describe(state: State): string {
  const approvals = `plan=${state.approvals.plan ?? "null"}, spec=${state.approvals.spec ?? "null"}`;
  return `задача ${state.task}: track=${state.track ?? "engineering"}, mode=${state.mode}, stage=${state.stage}, approvals(${approvals}); scenarioApproval=${state.scenarioApproval ?? "null"}`;
}

function hasSpec(cwd: string, state: State): boolean {
  if (state.track === undefined) return true; // Preserve legacy v2 validation.
  try {
    const dir = join(cwd, "spec", "changes", state.task);
    if (state.track === "exploration") {
      return readdirSync(dir).some((name) =>
        name.endsWith(".md") && name !== "intent.md" && name !== "decisions.md");
    }
    lstatSync(dir);
    return true;
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return false;
    throw error;
  }
}

function specArgs(cwd: string, state: State): string[] | null {
  const args = [SPEC_CHECK, "--change", state.task, "--mode",
    state.track === undefined ? state.mode : "quick", "--require-traceability",
    ...(state.track === undefined ? [] : ["--check-existing-project-files"])];
  if (hasSpec(cwd, state)) return args;
  try {
    lstatSync(join(cwd, "spec", "rules.md"));
    return [...args, "--project-rules-only"];
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
    throw error;
  }
}

function refuse(text: string): ToolResult {
  return { content: [{ type: "text", text }], details: { error: text }, isError: true };
}

function report(result: Result): ToolResult {
  if (!result.ok) return refuse(result.reason);
  const state = { ...result.state, track: result.state.track ?? "engineering" };
  return { content: [{ type: "text", text: describe(state) }], details: { state } };
}

export default function devPipelineController(pi: ExtensionAPI): void {
  // Manual activation: the controller's tools stay registered but inactive, so the model
  // never sees them until the user asks for the pipeline — `/dev-pipeline`,
  // `/skill:dev-pipeline`, or a phrase like «работай по dev-pipeline» in the raw input
  // (the `input` event fires before skill and template expansion).
  const PIPELINE_TOOLS = ["pipeline_state", "pipeline_gate", "pipeline_check", ...Object.keys(SCENARIO_TOOLS)] as const;
  const ACTIVATION = /\/dev-pipeline\b|\/skill:dev-pipeline\b|по\s+dev-pipeline/i;

  pi.on("input", (event) => {
    if (!ACTIVATION.test(event.text)) return undefined;
    const active = pi.getActiveTools();
    const missing = PIPELINE_TOOLS.filter((name) => !active.includes(name));
    if (missing.length > 0) pi.setActiveTools([...active, ...missing]);
    return undefined;
  });
  pi.on("tool_call", (event, ctx) => {
    const { toolName, input } = event;
    const writing = toolName === "edit" || toolName === "write";
    if (!writing && toolName !== "subagent" && toolName !== "subagent_launch") return undefined;
    let state: State | null;
    try {
      state = loadState(join(ctx.cwd, CONFIG_DIR_NAME, "pipeline-state.json"));
      if (writing) {
        if ("path" in input && apiProfile(ctx.cwd) && isGeneratedPath(ctx.cwd, input.path)) {
          return { block: true, reason: "dev-pipeline: generated/ управляется одобренной генерацией. Используй generate_api_client на стадии implementation." };
        }
        if (!state || (state.stage !== "requirements" && state.stage !== "architecture")) return;
        if ("path" in input && isPreparationPath(ctx.cwd, input.path)) return;
        return {
          block: true,
          reason: `dev-pipeline: ${toolName} заблокирован на стадии ${state.stage}. ` +
            "Заверши согласования и вызови pipeline_state action=advance до implementation. " +
            "До этого разрешены только спецификации и тесты в spec/ и tests/.",
        };
      }
    } catch (error) {
      // Fail closed (R6): an unreadable file still means a task may be active.
      const detail = error instanceof Error ? error.message : String(error);
      return { block: true, reason: `dev-pipeline: guard не смог прочитать состояние (${detail})` };
    }
    const decision = decideDispatch(state, toolName, input, Boolean(state?.scenarioApproval) || scenarioEnabled(ctx.cwd));
    return decision.block ? decision : undefined;
  });

  pi.registerTool({
    name: "pipeline_state",
    label: "Pipeline State",
    defaultActive: false,
    description:
      "Состояние задачи dev-pipeline: track=exploration|engineering независимо от mode=quick|standard|full. " +
      "Действия: init, show, switch, request_approval (только через подтверждение пользователя), " +
      "для plan / plan_and_spec передай полный текст plan (исследование: goal, boundaries, success_criteria). " +
      "advance (один шаг; до правок кода перейди в implementation, в done — после проверок ledger и спецификации). " +
      "scenarioApproval — сохранённый SHA одобрения сценариев, отдельно от approvals.spec.",
    parameters: StateParams,

    async execute(_toolCallId, params, signal, _onUpdate, ctx) {
      const statePath = join(ctx.cwd, CONFIG_DIR_NAME, "pipeline-state.json");
      const current = () => loadState(statePath);

      try {
        switch (params.action) {
          case "init": {
            const { task, mode } = params;
            if (!task) return refuse("init требует task");
            if (!mode) return refuse("init требует mode");
            return report(await exclusive(statePath, async () =>
              initState(statePath, task, mode as Mode, params.track as Track | undefined),
            ));
          }

          case "switch": {
            const task = params.task;
            if (!task) return refuse("switch требует task");
            // A switch must never wait out a running gate and silently retarget later calls.
            if (existsSync(`${statePath}.lock`)) return refuse("контроллер занят, switch отклонён");
            return report(await exclusive(statePath, async () =>
              switchTask(statePath, task, params.mode as Mode | undefined, params.track as Track | undefined),
            ));
          }

          case "show": {
            const state = current();
            if (!state) return refuse(`нет активной задачи: файл ${statePath} отсутствует`);
            return report({ ok: true, state });
          }

          case "request_approval": {
            const { kind } = params;
            if (!kind) return refuse("request_approval требует kind (plan_and_spec|plan|spec|scenarios)");
            if (!ctx.hasUI) {
              return refuse(
                "request_approval недоступен: подтверждение запрашивается у пользователя через " +
                  "ctx.ui.confirm, а в print/json-режиме UI отсутствует. Запустите pi в TUI.",
              );
            }
            const state = current();
            if (!state) return refuse(`нет активной задачи: файл ${statePath} отсутствует`);
            if (kind === "scenarios") {
              const reviewed = await exclusive(statePath, async (owner) => {
                const latest = current();
                if (latest?.task !== state.task || latest.created_at !== state.created_at)
                  throw new Error("Задача изменилась перед просмотром критериев");
                return pi.exec(scenarioPython(), scenarioArgs("review", state.task, owner), { cwd: ctx.cwd });
              });
              if (reviewed.code !== 0) return refuse(reviewed.stderr || reviewed.stdout);
              const { sha256 } = JSON.parse(reviewed.stdout);
              if (typeof sha256 !== "string" || !/^[a-f0-9]{64}$/.test(sha256)) return refuse("Некорректный хеш критериев");
              const accepted = await ctx.ui.confirm(
                "Независимая проверка критериев приёмки",
                "Задача " + state.task + ". Проверены изменения тестов, удалённые сценарии и основания RED или исходного PASS?\n" + reviewed.stdout,
              );
              if (!accepted) return refuse("Критерии не одобрены");
              return await exclusive(statePath, async (owner) => {
                const latest = current();
                if (latest?.task !== state.task || latest.created_at !== state.created_at)
                  return refuse("Задача изменилась во время подтверждения");
                const lock = readFileSync(join(ctx.cwd, "spec", "scenarios.lock.json"));
                if (createHash("sha256").update(lock).digest("hex") !== sha256)
                  return refuse("Критерии изменились во время подтверждения");
                // Artifact inputs may change even if the frozen file did not.
                const rechecked = await pi.exec(scenarioPython(), scenarioArgs("review", state.task, owner), { cwd: ctx.cwd });
                if (rechecked.code !== 0 || JSON.parse(rechecked.stdout).sha256 !== sha256)
                  return refuse("Критерии изменились во время подтверждения: " + (rechecked.stderr || rechecked.stdout));
                const next = { ...latest, scenarioApproval: sha256, updated_at: new Date().toISOString() };
                saveState(statePath, next);
                return report({ ok: true, state: next });
              });
            }
            let reviewedState = state;
            let planText: string | undefined;
            if (kind === "plan" || kind === "plan_and_spec") {
              const { plan, goal, boundaries, success_criteria } = params;
              if (state.track === "exploration") {
                if (![goal, boundaries, success_criteria].every((value) =>
                  typeof value === "string" && value.trim().length > 0)) {
                  return refuse("для подтверждения исследования требуются непустые goal, boundaries и success_criteria");
                }
                if (plan !== undefined) {
                  return refuse("план исследования передаётся в goal, boundaries и success_criteria, без отдельного plan");
                }
                planText = `Цель: ${goal}\nГраницы: ${boundaries}\nКритерии успеха: ${success_criteria}`;
              } else {
                if (typeof plan !== "string" || !plan.trim()) {
                  return refuse("для подтверждения требуется непустой текст плана в параметре plan");
                }
                planText = plan;
              }
              if (planText.length > PLAN_MAX_LENGTH || planText.split("\n").length > PLAN_MAX_LINES) {
                return refuse(`план слишком длинный: передай полный краткий план до ${PLAN_MAX_LENGTH} знаков и ${PLAN_MAX_LINES} строк`);
              }
              if (UNSAFE_PLAN_TEXT.test(planText.replaceAll("\n", "")) || UNSAFE_PLAN_TEXT.test(state.task)) {
                return refuse("план и идентификатор задачи не должны содержать управляющих символов");
              }
              const sha256 = createHash("sha256").update(planText).digest("hex");
              const submitted = await exclusive(statePath, async (): Promise<Result> => {
                const latest = current();
                if (latest?.task !== state.task || latest.created_at !== state.created_at || latest.track !== state.track) {
                  return { ok: false, reason: "задача изменилась перед показом плана" };
                }
                if (latest.stage !== "requirements" && latest.stage !== "architecture") {
                  return { ok: false, reason: "план можно согласовать только до implementation (requirements/architecture)" };
                }
                if (signal?.aborted) return { ok: false, reason: "подтверждение плана отменено" };
                if (latest.planReview?.sha256 === sha256 && latest.approvals.plan !== null) {
                  return { ok: true, state: latest };
                }
                // Reserve this exact submission before releasing the lock for the dialog.
                // A nonce also rejects an old answer after A → B → A.
                const next = {
                  ...latest,
                  version: PLAN_STATE_VERSION,
                  planReview: { sha256, id: randomUUID() },
                  approvals: { ...latest.approvals, plan: null },
                  updated_at: new Date().toISOString(),
                };
                saveState(statePath, next);
                return { ok: true, state: next };
              });
              if (!submitted.ok) return refuse(submitted.reason);
              reviewedState = submitted.state;
            }
            const subject = kind === "plan_and_spec" ? "план и спеку" : `"${kind}"`;
            const title = "dev-pipeline: подтверждение";
            const question = `Подтвердить ${subject} для задачи ${reviewedState.task} (stage=${reviewedState.stage}, mode=${reviewedState.mode})?`;
            const confirmed = planText === undefined
              ? await ctx.ui.confirm(title, question)
              : await confirmPlan(ctx, title, `${question}\n\nПлан:\n${planText}`, signal);
            return report(
              await exclusive(statePath, async () => {
                const latest = current();
                if (!latest) return { ok: false, reason: `нет активной задачи: файл ${statePath} отсутствует` };
                // The dialog was shown for `state`: a parallel init may have replaced the file
                // while it was open. The task name alone is not identity — a re-init of the same
                // name is a new generation (new created_at, approvals reset) and must not take
                // this approval. created_at is written only by initState.
                if (latest.task !== state.task || latest.created_at !== state.created_at) {
                  return {
                    ok: false,
                    reason:
                      `задача/поколение сменилось во время подтверждения: ` +
                      `"${state.task}"@${state.created_at} → "${latest.task}"@${latest.created_at}; ` +
                      `approval не записан`,
                  };
                }
                if (planText !== undefined && (
                  latest.stage !== reviewedState.stage ||
                  latest.mode !== reviewedState.mode ||
                  latest.track !== reviewedState.track ||
                  latest.planReview?.id !== reviewedState.planReview?.id ||
                  latest.planReview?.sha256 !== reviewedState.planReview?.sha256
                )) {
                  return { ok: false, reason: "план или стадия изменились во время подтверждения; согласуй актуальный план" };
                }
                const applied = applyApproval(latest, kind as ApprovalKind,
                  planText === undefined ? confirmed : confirmed === true && !signal?.aborted);
                // No-op re-confirmation keeps the file's bytes and mtime untouched (T18).
                if (applied.ok && applied.state !== latest) saveState(statePath, applied.state);
                return applied;
              }),
            );
          }

          case "advance": {
            return report(
              await exclusive(statePath, async (owner) => {
                const state = current();
                if (!state) return { ok: false, reason: `нет активной задачи: файл ${statePath} отсутствует` };
                const scenarios = Boolean(state.scenarioApproval) || scenarioEnabled(ctx.cwd);
                if (state.stage === "architecture" && scenarios) {
                  const ready = await pi.exec(scenarioPython(), scenarioArgs("ready", state.task, owner), { cwd: ctx.cwd });
                  if (ready.code !== 0) return { ok: false, reason: "Scenario QA: " + (ready.stderr || ready.stdout) };
                }
                let gatesExit: number | undefined;
                if (state.stage === "verification") {
                  const ledger = join(ctx.cwd, CONFIG_DIR_NAME, "gates.jsonl");
                  const reviews = join(ctx.cwd, CONFIG_DIR_NAME, "reviews");
                  const checked = await pi.exec(
                    "python3",
                    [CHECK_GATES, ...buildCheckGatesArgs(state.mode, state.task, ledger, reviews)],
                    { cwd: ctx.cwd },
                  );
                  // First red gate decides; a red check_gates.py skips the spec pass.
                  gatesExit = checked.code;
                  if (gatesExit === 0) {
                    const args = specArgs(ctx.cwd, state);
                    if (args) {
                      const spec = await pi.exec("python3", args, { cwd: ctx.cwd });
                      gatesExit = spec.code;
                    }
                  }
                }
                if (state.stage === "verification" && gatesExit === 0 && scenarios) {
                  const gate = await pi.exec(scenarioPython(), scenarioArgs("verify", state.task, owner), { cwd: ctx.cwd });
                  if (gate.code !== 0) return { ok: false, reason: "Scenario Gate: " + (gate.stderr || gate.stdout) };
                }
                const applied = applyAdvance(state, gatesExit);
                if (applied.ok) saveState(statePath, applied.state);
                return applied;
              }),
            );
          }

          default:
            // Fail closed: the enum can drift from the switch, and `undefined` is never a result.
            return refuse(`неизвестное действие: ${String(params.action)}`);
        }
      } catch (error) {
        // Fail closed at the tool seam: a damaged state file or a failing read is a refusal,
        // never an escaping throw (F1/T22) — nothing was written, so refusing loses nothing.
        return refuse(error instanceof Error ? error.message : String(error));
      }
    },
  });

  pi.registerTool({
    name: "pipeline_gate",
    label: "Pipeline Gate",
    defaultActive: false,
    description:
      "Запуск machine gate через scripts/run_gate.py: команда действительно исполняется, " +
      "её реальный exit пишется в ledger .pi/gates.jsonl. task берётся из активного состояния.",
    parameters: GateParams,

    async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
      const statePath = join(ctx.cwd, CONFIG_DIR_NAME, "pipeline-state.json");
      try {
        return await exclusive(statePath, async () => {
        // Read, don't run: without an active task there is nothing to attribute a ledger line to.
        const state = loadState(statePath);
        if (!state) {
          return refuse(`нет активной задачи: файл ${statePath} отсутствует; gate не запущен`);
        }
        const ledger = join(ctx.cwd, CONFIG_DIR_NAME, "gates.jsonl");
        const run = await pi.exec(
          "python3",
          [
            RUN_GATE,
            ...buildRunGateArgs(state.task, ledger, params.gate as string, params.actor as string, params.command, {
              slice: params.slice,
              passed: params.passed,
              failed: params.failed,
              skipped: params.skipped,
              coverage: params.coverage,
              note: params.note,
            }),
          ],
          { cwd: ctx.cwd },
        );
        const output = [run.stdout, run.stderr].filter(Boolean).join("\n");
        const head = `gate ${params.gate} (задача ${state.task}, actor ${params.actor}): exit ${run.code}`;
        return {
          content: [{ type: "text", text: output ? `${head}\n${output}` : head }],
          details: {
            task: state.task,
            gate: params.gate,
            actor: params.actor,
            command: params.command,
            ledger,
            exit: run.code,
            output,
          },
          // A red gate is a real result, not a tool failure — the ledger line exists either way.
          isError: run.code !== 0,
        };
        });
      } catch (error) {
        // R5: a throwing pi.exec wrote nothing, so it is a refusal — never a gate result.
        return refuse(
          `gate ${params.gate} не запущен: ${error instanceof Error ? error.message : String(error)}`,
        );
      }
    },
  });

  pi.registerTool({
    name: "pipeline_check",
    label: "Pipeline Check",
    defaultActive: false,
    description:
      "Проверка ledger, контрактов ревью и существующей спецификации активной задачи; " +
      "для legacy-состояний Standard/Full также проверяет обязательные артефакты.",
    parameters: CheckParams,

    async execute(_toolCallId, _params, _signal, _onUpdate, ctx) {
      const statePath = join(ctx.cwd, CONFIG_DIR_NAME, "pipeline-state.json");
      try {
        return await exclusive(statePath, async (owner) => {
        const state = loadState(statePath);
        if (!state) {
          return refuse(`нет активной задачи: файл ${statePath} отсутствует; проверка не выполнена`);
        }
        const ledger = join(ctx.cwd, CONFIG_DIR_NAME, "gates.jsonl");
        const reviews = join(ctx.cwd, CONFIG_DIR_NAME, "reviews");
        const checked = await pi.exec(
          "python3",
          [CHECK_GATES, ...buildCheckGatesArgs(state.mode, state.task, ledger, reviews)],
          { cwd: ctx.cwd },
        );
        const output = [checked.stdout, checked.stderr].filter(Boolean).join("\n");
        // A draft needs no change spec, but existing project rules must still be checked.
        const args = specArgs(ctx.cwd, state);
        const spec = args ? await pi.exec("python3", args, { cwd: ctx.cwd }) : null;
        const specOutput = spec ? [spec.stdout, spec.stderr].filter(Boolean).join("\n") : "";
        const broken = reviewReportIssues(reviews, state.task).filter((report) => report.issues.length > 0);
        const missing = state.track !== undefined || state.mode === "quick"
          ? [] : checkSpecArtifacts(ctx.cwd, state.task);
        const lines = [`check_gates.py (mode=${state.mode}, задача ${state.task}): exit ${checked.code}`];
        if (output) lines.push(output);
        if (spec) lines.push(`spec_check.py (изменение ${state.task}): exit ${spec.code}`);
        else lines.push("нет готовой спецификации для проверки");
        if (specOutput) lines.push(specOutput);
        for (const report of broken) {
          lines.push(`отчёт ревью ${report.file}: ${report.issues.join("; ")}`);
        }
        if (state.track === undefined && state.mode !== "quick") {
          lines.push(
            missing.length > 0
              ? `недостающие артефакты спеки: ${missing.join(", ")}`
              : "артефакты спеки: intent.md и дельта на месте",
          );
        }
        const scenarios = (state.scenarioApproval || scenarioEnabled(ctx.cwd))
          ? await pi.exec(scenarioPython(), scenarioArgs("drift", state.task, owner), { cwd: ctx.cwd })
          : null;
        if (scenarios) lines.push("Scenario Gate: " + (scenarios.stdout || scenarios.stderr));
        const failed = (scenarios !== null && scenarios.code !== 0) || checked.code !== 0 || (spec !== null && spec.code !== 0) || broken.length > 0 || missing.length > 0;
        return {
          content: [{ type: "text", text: lines.join("\n") }],
          details: {
            task: state.task,
            mode: state.mode,
            exit: checked.code,
            output,
            specExit: spec?.code ?? null,
            specOutput,
            scenarioExit: scenarios?.code ?? null,
            reviews: broken,
            missingArtifacts: missing,
          },
          isError: failed,
        };
        });
      } catch (error) {
        return refuse(
          `проверка не выполнена: ${error instanceof Error ? error.message : String(error)}`,
        );
      }
    },
  });

  for (const [name, [action, description]] of Object.entries(SCENARIO_TOOLS)) {
    pi.registerTool({
      name, label: name, description, defaultActive: false,
      parameters: Type.Object({
        id: Type.Optional(Type.String({ pattern: "^SC-[0-9]+$" })),
        bug: Type.Optional(Type.String({ pattern: "^BUG-[0-9]+$" })),
        existing: Type.Optional(Type.Array(Type.String({ pattern: "^SC-[0-9]+=.+" }), {
          description: "Только freeze_scenarios: SC-n=основание ранее подтверждённого поведения",
        })),
      }),
      async execute(_callId, params, signal, _update, ctx) {
        const path = join(ctx.cwd, CONFIG_DIR_NAME, "pipeline-state.json");
        try {
          return await exclusive(path, async (owner) => {
            const state = loadState(path);
            if (!state) return refuse("нет активной задачи");
            if (action === "codegen" && (state.stage !== "implementation" || !state.scenarioApproval))
              return refuse("Генерация SDK разрешена только в implementation с сохранённым scenarioApproval");
            if (action === "freeze" && state.stage !== "architecture")
              return refuse("Критерии QA фиксируются на стадии architecture");
            if (params.existing && action !== "freeze")
              return refuse("Параметр existing поддерживается только freeze_scenarios");
            if (["codegen", "codegen-check", "freeze"].includes(action) && (params.id || params.bug))
              return refuse("Для этого действия не указывай id или bug");
            const args = scenarioArgs(action, state.task, owner, [
              ...(params.id ? [params.id] : []),
              ...(params.bug ? ["--bug", params.bug] : []),
              ...(params.existing ?? []).flatMap((proof: string) => ["--existing", proof]),
            ]);
            const run = await pi.exec(scenarioPython(), args, { cwd: ctx.cwd, signal });
            const output = [run.stdout, run.stderr].filter(Boolean).join("\n");
            return {
              content: [{ type: "text" as const, text: output }],
              details: { task: state.task, exit: run.code }, isError: run.code !== 0,
            };
          });
        } catch (error) {
          return refuse(String(error));
        }
      },
    });
  }
}
