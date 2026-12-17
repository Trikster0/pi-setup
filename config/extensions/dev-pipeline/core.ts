// Pure dev-pipeline core: state file, stage automaton, approvals, spec artifact checks,
// review-report validation.
// No pi imports (R8/T12) — only node builtins, so `node --test core.test.ts` runs alone.
import { existsSync, mkdirSync, readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { createHash, randomUUID } from "node:crypto";
import { dirname, join } from "node:path";

export type Mode = "quick" | "standard" | "full";
export type Track = "exploration" | "engineering";
export type Stage = "requirements" | "architecture" | "implementation" | "verification" | "done";
export type ApprovalKind = keyof State["approvals"] | "plan_and_spec";

/** State file schema R1 — the single source of truth for one active task. */
export interface State {
  version: number;
  task: string;
  mode: Mode;
  track?: Track;
  stage: Stage;
  created_at: string;
  updated_at: string;
  scenarioApproval?: string;
  planReview?: { sha256: string; id: string };
  approvals: { plan: string | null; spec: string | null };
}

/** A refusal never mutates the input state; callers surface `reason` as isError. */
export type Result = { ok: true; state: State } | { ok: false; reason: string };

const NEXT_STAGE: Record<Stage, Stage | null> = {
  requirements: "architecture",
  architecture: "implementation",
  implementation: "verification",
  verification: "done",
  done: null,
};

// D4: architecture → implementation is the only gated transition before done.
const REQUIRED_APPROVALS: Record<Mode, (keyof State["approvals"])[]> = {
  quick: [],
  standard: ["plan", "spec"],
  full: ["plan", "spec"],
};

function requiredApprovals(state: State): (keyof State["approvals"])[] {
  if (state.track === "exploration") return ["plan"];
  if (state.track === "engineering" && state.mode !== "quick") return ["plan"];
  return REQUIRED_APPROVALS[state.mode];
}

/** Keep v2 until a plan is submitted; older controllers refuse to approve the v3 state. */
const STATE_VERSION = 2;
export const PLAN_STATE_VERSION = 3;
const TASK_ID = /^[a-zA-Z0-9][a-zA-Z0-9._-]*$/;

function nowIso(): string {
  return new Date().toISOString();
}

/** Copy with a fresh `updated_at`; inputs stay untouched. */
function touched(state: State): State {
  return { ...state, updated_at: nowIso() };
}

/** R1: an approval is a timestamp or null — a missing key reads as undefined and is neither. */
function isApprovalOrNull(value: unknown): value is string | null {
  return value === null || typeof value === "string";
}

/** R1 shape check: only the declared fields of the right type pass (T15/T20/T22). */
function isState(value: unknown): value is State {
  if (typeof value !== "object" || value === null) return false;
  const state = value as Partial<State>;
  const approvals = state.approvals;
  const planReview = state.planReview;
  return (
    (state.version === STATE_VERSION ? planReview === undefined : (
      state.version === PLAN_STATE_VERSION && planReview != null && typeof planReview === "object" &&
      typeof planReview.sha256 === "string" && /^[a-f0-9]{64}$/.test(planReview.sha256) &&
      typeof planReview.id === "string" && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(planReview.id)
    )) &&
    typeof state.task === "string" &&
    typeof state.stage === "string" &&
    Object.hasOwn(NEXT_STAGE, state.stage) &&
    typeof state.mode === "string" &&
    Object.hasOwn(REQUIRED_APPROVALS, state.mode) &&
    (state.track === undefined || state.track === "exploration" || state.track === "engineering") &&
    typeof state.created_at === "string" &&
    typeof state.updated_at === "string" &&
    (state.scenarioApproval === undefined || (typeof state.scenarioApproval === "string" && /^[a-f0-9]{64}$/.test(state.scenarioApproval))) &&
    typeof approvals === "object" &&
    approvals !== null &&
    isApprovalOrNull(approvals.plan) &&
    isApprovalOrNull(approvals.spec)
  );
}

export function loadState(path: string): State | null {
  let raw: string;
  try {
    raw = readFileSync(path, "utf8");
  } catch (error) {
    if ((error as { code?: string }).code === "ENOENT") return null;
    throw error;
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    // Fail closed: a damaged state file is never silently replaced by an empty one.
    throw new Error(`повреждённый файл состояния ${path}: не JSON`);
  }
  // Fail closed on shape too: a newer/older/garbled file is never read as a valid state,
  // so init cannot mistake it for a finished task and overwrite it (T15).
  if (!isState(parsed)) {
    throw new Error(
      `повреждённый файл состояния ${path}: неверная схема R1 (ожидается version ${STATE_VERSION} или ${PLAN_STATE_VERSION}); ` +
        `пересоздай задачу через pipeline_state init`,
    );
  }
  return parsed;
}

export function saveState(path: string, state: State): void {
  // ponytail: plain writeFileSync, no temp+rename; single-process writes are serialized
  // by the pi mutation queue. Ceiling: a read taken outside that queue (e.g. a parallel
  // `show`) can land inside the non-atomic write window and see a torn file — such a read
  // then fails closed as "повреждённый файл состояния" instead of corrupting state.
  // Upgrade to temp+rename replacement if reads ever matter more than diff noise.
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, `${JSON.stringify(state, null, 2)}\n`);
}

/** Create the state file; refuses while another task is active (D9), overwrites after `done`. */
export function initState(path: string, task: string, mode: Mode, track?: Track): Result {
  if (typeof task !== "string" || !TASK_ID.test(task)) {
    return { ok: false, reason: "неверный идентификатор задачи" };
  }
  // Boundary guard: a mode outside the R1 enum would be written as-is and brick the next
  // loadState (isState rejects it), so init refuses before touching the file.
  // typeof first: Object.hasOwn coerces the key via ToPropertyKey, so an object whose
  // toString() returns an enum member would pass a hasOwn-only check.
  if (typeof mode !== "string" || !Object.hasOwn(REQUIRED_APPROVALS, mode)) {
    return { ok: false, reason: `неизвестный режим ${mode}: init отказывает` };
  }
  if (track !== "exploration" && track !== "engineering") {
    return { ok: false, reason: `для новой задачи требуется track=exploration|engineering (получено ${track})` };
  }
  const existing = loadState(path);
  if (existing && existing.stage !== "done") {
    return {
      ok: false,
      reason: `активная задача "${existing.task}" не завершена (stage=${existing.stage}); init отказывает`,
    };
  }
  const stamp = nowIso();
  const state: State = {
    version: STATE_VERSION,
    task,
    mode,
    ...(track === undefined ? {} : { track }),
    stage: "requirements",
    created_at: stamp,
    updated_at: stamp,
    approvals: { plan: null, spec: null },
  };
  saveState(path, state);
  return { ok: true, state };
}

/** Save the active state before selecting another task; snapshots never imply approval. */
export function switchTask(path: string, task: string, mode?: Mode, track?: Track): Result {
  if (track !== undefined && track !== "exploration" && track !== "engineering") {
    return { ok: false, reason: `неизвестная зрелость ${track}: switch отказывает` };
  }
  if (typeof task !== "string" || !TASK_ID.test(task)) {
    return { ok: false, reason: "неверный идентификатор задачи" };
  }
  const active = loadState(path);
  if (!active) return { ok: false, reason: "нет активной задачи" };
  if (active.task === task) return { ok: true, state: active };
  const dir = join(dirname(path), "pipeline-tasks");
  const snapshot = (name: string) => join(dir, `${createHash("sha256").update(name).digest("hex")}.json`);
  const target = loadState(snapshot(task));
  if (target && target.task !== task) return { ok: false, reason: "снимок относится к другой задаче" };
  if (!target && (!mode || !Object.hasOwn(REQUIRED_APPROVALS, mode))) {
    return { ok: false, reason: "для новой задачи требуется mode" };
  }
  if (!target && track === undefined) {
    return { ok: false, reason: "для новой задачи требуется track=exploration|engineering" };
  }
  const stamp = nowIso();
  const next: State = target ?? { version: STATE_VERSION, task, mode: mode as Mode, ...(track === undefined ? {} : { track }), stage: "requirements", created_at: stamp, updated_at: stamp, approvals: { plan: null, spec: null } };
  mkdirSync(dir, { recursive: true });
  const atomicSave = (destination: string, state: State) => {
    const temp = `${destination}.${randomUUID()}.tmp`;
    writeFileSync(temp, `${JSON.stringify(state, null, 2)}\n`, { flag: "wx" });
    renameSync(temp, destination);
  };
  atomicSave(snapshot(active.task), active);
  atomicSave(path, next);
  return { ok: true, state: next };
}

/** Record a user confirmation; an approval already set is never reset or restamped. */
export function applyApproval(state: State, kind: ApprovalKind, confirmed: boolean): Result {
  if (kind !== "plan" && kind !== "spec" && kind !== "plan_and_spec") {
    return { ok: false, reason: `неизвестное подтверждение ${kind}: approval не установлен` };
  }
  if (!confirmed) {
    return { ok: false, reason: `подтверждение ${kind} не получено; approval не установлен` };
  }
  const keys = kind === "plan_and_spec" ? (["plan", "spec"] as const) : [kind];
  if (keys.every((key) => state.approvals[key] !== null)) return { ok: true, state };
  const approvals = { ...state.approvals };
  const stamp = nowIso();
  for (const key of keys) approvals[key] ??= stamp;
  return { ok: true, state: touched({ ...state, approvals }) };
}

/**
 * One step forward along the D4 chain. Pure: the caller runs `check_gates.py` and passes
 * its exit as `gatesExit`, so entering `done` cannot be faked from inside.
 */
export function applyAdvance(state: State, gatesExit?: number): Result {
  // Mirror of the stage guard: REQUIRED_APPROVALS[state.mode] must never be read for an
  // unknown mode (it would be undefined → TypeError instead of a Result refusal).
  if (typeof state.mode !== "string" || !Object.hasOwn(REQUIRED_APPROVALS, state.mode)) {
    return { ok: false, reason: `неизвестный режим ${state.mode}: переход невозможен` };
  }
  // hasOwn, not `next === undefined`: an inherited Object.prototype key ("toString")
  // would otherwise resolve and be written back as a stage (F2/T23).
  if (typeof state.stage !== "string" || !Object.hasOwn(NEXT_STAGE, state.stage)) {
    return { ok: false, reason: `неизвестная стадия ${state.stage}: переход невозможен` };
  }
  const next = NEXT_STAGE[state.stage];
  if (next === null) {
    return { ok: false, reason: `стадия ${state.stage} терминальна: переход невозможен` };
  }
  if (state.stage === "architecture") {
    // `== null`, not `=== null`: a missing key (undefined) is not a granted approval (M1b/T20).
    const missing = requiredApprovals(state).filter((kind) => state.approvals[kind] == null);
    if (missing.length > 0) {
      return {
        ok: false,
        reason: `вход в implementation требует подтверждений (mode=${state.mode}): ${missing.join(", ")}`,
      };
    }
  }
  if (next === "done") {
    if (gatesExit === undefined) {
      return { ok: false, reason: "переход в done требует результата check_gates.py (gatesExit)" };
    }
    if (gatesExit !== 0) {
      return {
        ok: false,
        reason: `машинные гейты (check_gates.py + spec_check.py) завершились с выходом ${gatesExit}; стадия остаётся verification`,
      };
    }
  }
  return { ok: true, state: touched({ ...state, stage: next }) };
}

/** R6/D5: only these agents are gated; reviewer/scout/architect and unknown names pass. */
const GATED_AGENTS = ["worker", "qa"];
/** Stages before implementation: dispatch of a gated agent there is always refused. */
const GATED_STAGES: Stage[] = ["requirements", "architecture"];
const GUARDED_TOOLS = ["subagent", "subagent_launch"];

export interface Dispatch {
  block: boolean;
  reason?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/** R6: agent names live in `agent`, `tasks[].agent`, `chain[].agent`, `chain[].parallel[].agent`. */
function collectAgents(container: unknown, names: string[]): void {
  if (!isRecord(container)) return;
  if (typeof container.agent === "string") names.push(container.agent);
  for (const key of ["tasks", "chain"]) {
    const list = container[key];
    if (!Array.isArray(list)) continue;
    for (const item of list) {
      collectAgents(item, names);
      if (isRecord(item) && Array.isArray(item.parallel)) {
        for (const child of item.parallel) collectAgents(child, names);
      }
    }
  }
}

/**
 * R6/R9 transition guard (D5). The caller loads `state` (null when no task file exists)
 * and owns the fail-closed path for a damaged file; this function only decides.
 */
export function decideDispatch(state: State | null, toolName: string, input: unknown, scenarios = false): Dispatch {
  if (state === null) return { block: false };
  if (!GUARDED_TOOLS.includes(toolName)) return { block: false };
  if (!scenarios && state.mode === "quick" && state.track !== "exploration") return { block: false };
  // A management/control call (`action`) is not a dispatch and is never refused.
  if (isRecord(input) && input.action !== undefined) return { block: false };
  const names: string[] = [];
  collectAgents(input, names);
  if (isRecord(input)) collectAgents(input.args, names);
  // `== null`, not `=== null`: a missing key is not a granted approval (M1b/T20).
  const missing = requiredApprovals(state).filter((kind) => state.approvals[kind] == null);
  const agent = names.find((name) => {
    if (scenarios && name === "qa" && state.stage === "architecture" && missing.length === 0) return false;
    return GATED_AGENTS.includes(name) || (scenarios && ["rust-developer", "python-developer"].includes(name));
  });
  if (agent === undefined) return { block: false };
  const earlyStage = GATED_STAGES.includes(state.stage);
  if (!earlyStage && missing.length === 0) return { block: false };
  const why = earlyStage
    ? `стадия ${state.stage} предшествует implementation`
    : `не закрыты подтверждения (${missing.join(", ")})`;
  return { block: true, reason: `dev-pipeline: dispatch агента ${agent} заблокирован — ${why}` };
}

/**
 * check_gates.py argv after the script path: `ledger` is positional in its argparse
 * (no `--ledger` flag exists), so it sits as a bare element between `--task` and `--reviews`.
 */
export function buildCheckGatesArgs(
  mode: Mode,
  task: string,
  ledgerPath: string,
  reviewsPath: string,
): string[] {
  return ["--mode", mode, "--task", task, ledgerPath, "--reviews", reviewsPath];
}

/**
 * run_gate.py argv after the script path: every flag is named here (`--ledger` included),
 * and the trailing `--` keeps the command from being re-parsed as runner flags.
 */
export interface GateDetails {
  slice?: number;
  passed?: number;
  failed?: number;
  skipped?: number;
  coverage?: number;
  note?: string;
}

export function buildRunGateArgs(
  task: string,
  ledgerPath: string,
  gate: string,
  actor: string,
  command: string[],
  details: GateDetails = {},
): string[] {
  const args = [
    "--task",
    task,
    "--ledger",
    ledgerPath,
    "--gate",
    gate,
    "--actor",
    actor,
  ];
  // run_gate.py defaults --slice to 0; the ledger contract needs the use-case number, and the
  // counters/coverage/note are what check_gates.py reads for the per-use-case checks.
  if (details.slice !== undefined) args.push("--slice", String(details.slice));
  for (const name of ["passed", "failed", "skipped", "coverage"] as const) {
    const value = details[name];
    if (value !== undefined) args.push(`--${name}`, String(value));
  }
  if (details.note !== undefined) args.push("--note", details.note);
  args.push("--", ...command);
  return args;
}

const REVIEW_SEVERITIES = ["critical", "major", "minor", "nit"];
const REVIEW_VERDICTS = ["approve", "request_changes"];
/** intent.md plus at least one capability delta — the minimum a change must carry. */
const SPEC_INTENT = "intent.md";
/** Journal of business-logic answers: part of the change, but not a capability delta. */
const SPEC_DECISIONS = "decisions.md";

/** review-contract.md: exactly `length` lowercase hex characters. */
function isHex(value: unknown, length: number): boolean {
  return typeof value === "string" && value.length === length && /^[0-9a-f]+$/.test(value);
}

/** review-contract.md: a finding without a plain-language explanation is not reviewable. */
const EXPLAINED_FIELDS = ["file", "issue", "what_happens", "impact"];
/** review-contract.md: blocking severities must carry evidence, or move to `unverified`. */
const EVIDENCED_SEVERITIES = ["critical", "major"];

/** Whether one finding satisfies the contract: severity, location, explanation, evidence. */
function findingIssues(finding: unknown, index: number): string[] {
  const at = `findings[${index}]`;
  if (typeof finding !== "object" || finding === null) return [`${at} не объект`];
  const entry = finding as Record<string, unknown>;
  const issues: string[] = [];
  if (!REVIEW_SEVERITIES.includes(entry.severity as string)) {
    issues.push(`${at}.severity вне critical|major|minor|nit`);
  }
  for (const field of EXPLAINED_FIELDS) {
    if (typeof entry[field] !== "string" || (entry[field] as string).length === 0) {
      issues.push(`${at}.${field} отсутствует или пуст`);
    }
  }
  if (!Array.isArray(entry.evidence)) {
    issues.push(`${at}.evidence не массив`);
  } else if (EVIDENCED_SEVERITIES.includes(entry.severity as string) && entry.evidence.length === 0) {
    issues.push(`${at}.evidence пуст при severity=${entry.severity}: перенеси в unverified`);
  }
  return issues;
}

/**
 * R7: check one review report against review-contract.md. Returns human-readable issues
 * naming the offending field; never throws, so a malformed file cannot escape the tool.
 */
export function validateReviewReport(data: unknown): { issues: string[] } {
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    return { issues: ["отчёт ревью: ожидается JSON-объект"] };
  }
  const report = data as Record<string, unknown>;
  const issues: string[] = [];
  if (typeof report.reviewer !== "string" || report.reviewer.length === 0) {
    issues.push("отчёт ревью: поле reviewer отсутствует или пустое");
  }
  if (!isHex(report.base_commit, 40)) {
    issues.push("отчёт ревью: поле base_commit не 40 hex-символов");
  }
  if (!isHex(report.diff_sha256, 64)) {
    issues.push("отчёт ревью: поле diff_sha256 не 64 hex-символа");
  }
  if (typeof report.summary_for_user !== "string" || report.summary_for_user.trim().length === 0) {
    issues.push("отчёт ревью: поле summary_for_user отсутствует или пусто");
  }
  if (!REVIEW_VERDICTS.includes(report.verdict as string)) {
    issues.push("отчёт ревью: поле verdict вне approve|request_changes");
  }
  if (!Array.isArray(report.findings)) {
    issues.push("отчёт ревью: поле findings не массив");
  } else {
    report.findings.forEach((finding, index) => {
      issues.push(...findingIssues(finding, index));
    });
  }
  if (!Array.isArray(report.unverified)) {
    issues.push("отчёт ревью: поле unverified не массив");
  }
  return { issues };
}

/** R7: the spec artifacts of `task` that are absent under `cwd` (empty = complete). */
export function checkSpecArtifacts(cwd: string, task: string): string[] {
  const dir = join("spec", "changes", task);
  const missing: string[] = [];
  if (!existsSync(join(cwd, dir, SPEC_INTENT))) missing.push(join(dir, SPEC_INTENT));
  let names: string[] = [];
  try {
    names = readdirSync(join(cwd, dir));
  } catch {
    // An absent change directory is two missing artifacts, not a crash.
    names = [];
  }
  const deltas = names.filter(
    (name) => name.endsWith(".md") && name !== SPEC_INTENT && name !== SPEC_DECISIONS,
  );
  if (deltas.length === 0) missing.push(join(dir, "<capability>.md"));
  return missing;
}

/**
 * R7: contract issues of every `.pi/reviews/*.json`, reported per file. An absent review
 * directory means no reports yet, not a violation — check_gates.py decides what is missing.
 */
export function reviewReportIssues(reviewsDir: string, task?: string): { file: string; issues: string[] }[] {
  let names: string[];
  try {
    names = readdirSync(reviewsDir).filter((name) => name.endsWith(".json")).sort();
  } catch {
    return [];
  }
  return names.filter((name) => {
    if (!task) return true;
    const match = /^(.*)-(\d+)-(.+)\.json$/.exec(name);
    // Unattributable reports cannot safely be ignored.
    return !match || match[1] === task;
  }).map((name) => {
    try {
      const parsed: unknown = JSON.parse(readFileSync(join(reviewsDir, name), "utf8"));
      return { file: name, issues: validateReviewReport(parsed).issues };
    } catch (error) {
      return { file: name, issues: [`невалидный JSON: ${(error as Error).message}`] };
    }
  });
}
