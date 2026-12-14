# Retrospective procedure

## Purpose

A retrospective measures which gate actually caught what, so pipeline changes are driven by
data instead of intuition. Data sources:

- the gate ledger `.pi/gates.jsonl` — runs, failures, escape lines;
- the saved review reports `.pi/reviews/*.json` — findings by source and severity;
- existing harness usage/timing evidence, when available — actual cost, elapsed time,
  delegation/handoff count, repeated commands, and rework. Mark unavailable metrics as
  unknown; token counts alone are not billed cost.

## Level A — per run

Every final report includes a findings-by-source table and every escape line with
attribution (`introduced-by:<use case>` / `should-have-been-caught-by:<gate>` from the gate
ledger `note`). Table format (3-row example):

| Source | Severity counts | Example |
|---|---|---|
| review-tests | 2 major, 5 minor, 3 nit | boundary case missing in `parse_window` |
| ruff | 40 nit | unused import in `pipeline/runner.py` |
| lead re-run | 1 major | wrong exit code reported for a gate |

## Level B — periodic

Every Retrospective window (Tunables), run:

    python3 scripts/check_gates.py retro .pi/gates.jsonl --reviews .pi/reviews/

The command aggregates catch counts per gate, escape concentration, and severity mix per
source. Append its output as a new dated section of `.pi/retro.md`.

## Compare execution strategies without new infrastructure

In the existing retrospective, record risk mode separately from execution strategy
(direct, delegated, mixed), independent-QA/review scopes, and any context refresh with its
observed trigger. Compare broadly similar tasks and report cost/time together with accepted
outcomes, rework, and escaped defects. Do not compare a cheap unfinished run with an accepted
one, or claim a small uncontrolled sample proves equal quality. Record missing observations
honestly. Use the existing reports and `.pi/retro.md`; no benchmark runner or telemetry service
is required. Zero observed defects is not evidence that a safety gate is unnecessary.

## Interpretation rules

- **Zero-catch gate:** a gate that caught nothing across a window is a demotion candidate
  (for example, make the performance budget optional for routine tasks).
- **Escape concentration:** a gate named repeatedly in escape lines is a strengthening
  candidate — add earlier checks so the defect is caught at the cheaper gate.
- **Noise:** a source with >=90% nit findings belongs to a linter/formatter, not reviewer
  attention.
- **Runs-vs-failures ratio:** many runs per failure means the gate is expensive for its
  yield — a cost signal, not an automatic cut.

## Two questions per retrospective

1. **What did the pipeline do?** Which gate caught what, what escaped, and at which stage.
2. **What must change in the agent's ENVIRONMENT so this error class stops recurring?**

Question 2 is the important one. An instruction the agent already had and still violated is
not fixed by restating it louder; it is fixed by making the correct action automatic or the
wrong action impossible. Mechanical errors belong in tools, not in more prose.

| Recurring problem | Remedy (environment, not prose) |
|---|---|
| Forgotten type imports | Linter / type checker rule in the machine gates |
| Repeated needless abstractions | Project coding standards checked in Standards Review |
| Ignoring existing APIs, rewriting what exists | LSP navigation, docs lookup, and research tooling wired into the task brief |
| Public contract violations | Final Specification Review against all scenarios; early risk checkpoints before dependent work or irreversible steps |
| A check silently skipped | Pipeline gate that fails on the missing ledger line |
| Confused domain terms | `GLOSSARY.md` entry, used consistently in code and specs |
| Repeated test mistakes (weak asserts, mocked behavior, invented expectations) | Risk-based rules in `references/testing.md`, checked in a risk-selected review |

Principle: convert mechanical errors into automated checks or structural constraints. Only
judgement calls that no check can express stay as written guidance.

## Decision rule

Retrospectives only propose changes in `.pi/retro.md` and present them to the user. Never
auto-apply pipeline changes: demoting or strengthening a gate, changing Tunables, or dropping
checks requires explicit user approval.
