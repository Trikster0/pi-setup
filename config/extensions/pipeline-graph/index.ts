// Read-only view of the pi-pipeline spec graph inside pi via /pipeline-graph.
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// ponytail: fixed candidate list instead of shell PATH probing; add a path if the binary moves.
const BINARIES = [
  "pi-pipeline-ui",
  "/Users/petrbai/.cargo/bin/pi-pipeline-ui",
  "/Users/petrbai/Documents/pi-pipeline-ui/target/release/pi-pipeline-ui",
];
const EXEC_TIMEOUT_MS = 3000;

type GraphResult = { ok: true; text: string } | { ok: false; text: string };

// The binary that worked last time; cleared output only on a successful run.
let resolvedBinary: string | undefined;

async function runGraph(
  pi: ExtensionAPI,
  cwd: string,
  task?: string,
): Promise<GraphResult> {
  const args = ["graph", cwd, "--format", "ascii", ...(task ? ["--task", task] : [])];
  let lastError = "pi-pipeline-ui not found";
  for (const bin of resolvedBinary ? [resolvedBinary] : BINARIES) {
    try {
      const result = await pi.exec(bin, args, { cwd, timeout: EXEC_TIMEOUT_MS });
      if (result.code === 0) {
        resolvedBinary = bin;
        return { ok: true, text: result.stdout.replace(/\s+$/, "") };
      }
      lastError = result.stderr.trim() || `exit ${result.code}`;
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
    }
  }
  return { ok: false, text: lastError };
}

// A missing state file is a normal empty pipeline, not an error worth showing raw.
// The checked directory is named so the output shows which cwd was searched.
function statusLine(stderr: string, cwd: string): string {
  const first = stderr.split("\n").find((line) => line.trim())?.replace(/^error:\s*/, "").trim();
  if (!first || /no --task|cannot read|no such file/i.test(first))
    return `pipeline: no active task in ${cwd}`;
  return `pipeline: ${first.slice(0, 80)}`;
}

export default function pipelineGraph(pi: ExtensionAPI): void {
  pi.registerCommand("pipeline-graph", {
    description: "Показать полный ascii-граф активной задачи pipeline (/pipeline-graph [--task T])",
    handler: async (args, ctx) => {
      const task = args.trim().replace(/^--task\s+/, "") || undefined;
      const result = await runGraph(pi, ctx.cwd, task);
      const text = result.ok ? result.text : statusLine(result.text, ctx.cwd);
      if (ctx.mode === "print") process.stdout.write(`${text}\n`);
      else ctx.ui.notify(text, result.ok ? "info" : "warning");
    },
  });
}
