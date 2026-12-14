// Thin pi binding for the dev-pipeline controller (D1): one tool, no logic of its own.
// Runtime imports: CONFIG_DIR_NAME + withFileMutationQueue (pi), Type (typebox),
// StringEnum (pi-ai). Everything else is a type import or a node builtin.
import { join } from "node:path";
import { lstatSync, mkdirSync, readdirSync, rmSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { StringEnum } from "@earendil-works/pi-ai";
import * as piSdk from "@earendil-works/pi-coding-agent";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

import {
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
async function exclusive<T>(statePath: string, fn: () => Promise<T>): Promise<T> {
  const lock = `${statePath}.lock`;
  mkdirSync(join(statePath, ".."), { recursive: true });
  try { mkdirSync(lock); } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "EEXIST") {
      throw new Error(`контроллер занят или осталась блокировка ${lock}; проверь активные процессы`);
    }
    throw error;
  }
  try { return await fn(); } finally { rmSync(lock, { recursive: true }); }
}

type MutationQueue = <T>(filePath: string, fn: () => Promise<T>) => Promise<T>;

// ponytail: pi-stub-hooks.mjs exposes only CONFIG_DIR_NAME, so the queue is read at
// runtime with a direct-call fallback; drop the fallback when the stub exports it.
const runQueued: MutationQueue =
  (piSdk as { withFileMutationQueue?: MutationQueue }).withFileMutationQueue ??
  ((_filePath, fn) => fn());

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

// gatesExit is deliberately absent (R4): only the real check_gates.py exit code decides.
const StateParams = Type.Object({
  action: StringEnum(["init", "show", "switch", "request_approval", "advance"] as const),
  task: Type.Optional(Type.String({ description: "Задача (init): идентификатор изменения, каталог spec/changes/<task>" })),
  mode: Type.Optional(StringEnum(["quick", "standard", "full"] as const)),
  track: Type.Optional(StringEnum(["exploration", "engineering"] as const)),
  kind: Type.Optional(StringEnum(["plan_and_spec", "plan", "spec"] as const)),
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
  return `задача ${state.task}: track=${state.track ?? "engineering"}, mode=${state.mode}, stage=${state.stage}, approvals(${approvals})`;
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
  const PIPELINE_TOOLS = ["pipeline_state", "pipeline_gate", "pipeline_check"] as const;
  const ACTIVATION = /\/dev-pipeline\b|\/skill:dev-pipeline\b|по\s+dev-pipeline/i;

  pi.on("input", (event) => {
    if (!ACTIVATION.test(event.text)) return undefined;
    const active = pi.getActiveTools();
    const missing = PIPELINE_TOOLS.filter((name) => !active.includes(name));
    if (missing.length > 0) pi.setActiveTools([...active, ...missing]);
    return undefined;
  });
  // R6/R9 (D5): registered synchronously with the factory, so the guard is in place before
  // the first tool call. `subagent_launch` is a registerTool tool and fires the same
  // tool_call event; every other tool name (pipeline_state/gate/check included) passes through.
  pi.on("tool_call", (event, ctx) => {
    const { toolName, input } = event;
    if (toolName !== "subagent" && toolName !== "subagent_launch") return undefined;
    let state: State | null;
    try {
      state = loadState(join(ctx.cwd, CONFIG_DIR_NAME, "pipeline-state.json"));
    } catch (error) {
      // Fail closed (R6): an unreadable file still means a task may be active.
      const detail = error instanceof Error ? error.message : String(error);
      return { block: true, reason: `dev-pipeline: guard не смог прочитать состояние (${detail})` };
    }
    const decision = decideDispatch(state, toolName, input);
    return decision.block ? decision : undefined;
  });

  pi.registerTool({
    name: "pipeline_state",
    label: "Pipeline State",
    defaultActive: false,
    description:
      "Состояние задачи dev-pipeline: track=exploration|engineering независимо от mode=quick|standard|full. " +
      "Действия: init, show, switch, request_approval (только через подтверждение пользователя), " +
      "advance (один шаг; в done — после проверок ledger и существующей спецификации)." ,
    parameters: StateParams,

    async execute(_toolCallId, params, _signal, _onUpdate, ctx) {
      const statePath = join(ctx.cwd, CONFIG_DIR_NAME, "pipeline-state.json");
      const current = () => loadState(statePath);

      try {
        switch (params.action) {
          case "init": {
            const { task, mode } = params;
            if (!task) return refuse("init требует task");
            if (!mode) return refuse("init требует mode");
            return report(await runQueued(statePath, async () =>
              exclusive(statePath, async () => initState(statePath, task, mode as Mode, params.track as Track | undefined)),
            ));
          }

          case "switch": {
            const task = params.task;
            if (!task) return refuse("switch требует task");
            return report(await runQueued(statePath, () => exclusive(statePath, async () =>
              switchTask(statePath, task, params.mode as Mode | undefined, params.track as Track | undefined),
            )));
          }

          case "show": {
            const state = current();
            if (!state) return refuse(`нет активной задачи: файл ${statePath} отсутствует`);
            return report({ ok: true, state });
          }

          case "request_approval": {
            const { kind } = params;
            if (!kind) return refuse("request_approval требует kind (plan_and_spec|plan|spec)");
            if (!ctx.hasUI) {
              return refuse(
                "request_approval недоступен: подтверждение запрашивается у пользователя через " +
                  "ctx.ui.confirm, а в print/json-режиме UI отсутствует. Запустите pi в TUI.",
              );
            }
            const state = current();
            if (!state) return refuse(`нет активной задачи: файл ${statePath} отсутствует`);
            let experiment = "";
            if (state.track === "exploration" && (kind === "plan" || kind === "plan_and_spec")) {
              const { goal, boundaries, success_criteria } = params;
              if (![goal, boundaries, success_criteria].every((value) =>
                typeof value === "string" && value.trim().length > 0)) {
                return refuse("для подтверждения исследования требуются непустые goal, boundaries и success_criteria");
              }
              experiment = `\nЦель: ${goal}\nГраницы: ${boundaries}\nКритерии успеха: ${success_criteria}`;
            }
            const subject = kind === "plan_and_spec" ? "план и спеку" : `"${kind}"`;
            const confirmed = await ctx.ui.confirm(
              "dev-pipeline: подтверждение",
              `Подтвердить ${subject} для задачи ${state.task} (stage=${state.stage}, mode=${state.mode})?${experiment}`,
            );
            return report(
              await runQueued(statePath, () => exclusive(statePath, async () => {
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
                const applied = applyApproval(latest, kind as ApprovalKind, confirmed);
                // No-op re-confirmation keeps the file's bytes and mtime untouched (T18).
                if (applied.ok && applied.state !== latest) saveState(statePath, applied.state);
                return applied;
              })),
            );
          }

          case "advance": {
            return report(
              await runQueued(statePath, () => exclusive(statePath, async () => {
                const state = current();
                if (!state) return { ok: false, reason: `нет активной задачи: файл ${statePath} отсутствует` };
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
                const applied = applyAdvance(state, gatesExit);
                if (applied.ok) saveState(statePath, applied.state);
                return applied;
              })),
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
        return await exclusive(statePath, async () => {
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
        const failed = checked.code !== 0 || (spec !== null && spec.code !== 0) || broken.length > 0 || missing.length > 0;
        return {
          content: [{ type: "text", text: lines.join("\n") }],
          details: {
            task: state.task,
            mode: state.mode,
            exit: checked.code,
            output,
            specExit: spec?.code ?? null,
            specOutput,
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
}
