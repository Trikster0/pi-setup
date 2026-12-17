---
name: dev-pipeline
description: >
  Risk-based development and verification for features, material fixes, research,
  refactoring, migrations, and architecture, security, concurrency, or performance
  changes. Separates exploratory work from stable engineering and scales verification
  to risk and maturity.
disable-model-invocation: true
---

# Dev Pipeline

## Development and verification policy

Optimize for correctness, simplicity, reproducibility, and iteration speed. Verification
must be proportional to the risk and maturity of the change.

- Distinguish exploratory work from stable engineering. Do not demand a fixed specification
  for an unresolved research hypothesis.
- TDD is optional. Select test-first, test-after, or experiment-first according to the
  uncertainty and risk. Known bugs and critical stable contracts call for test-first.
- Test stable observable behavior, core business logic, mathematical invariants, material
  edge cases, and known regressions. Use independently derived expected results.
- Do not require a minimum line or branch coverage. Measuring coverage is optional and
  coverage must never block acceptance or be used as a test target.
- Mutation testing is disabled by default; run it only on explicit user request or when
  project policy requires it, and classify the actual results
  (`references/mutation-testing.md`).
- Do not test trivial implementation details or write tests solely to increase coverage.
- Use small representative datasets for routine verification. Justify and budget expensive
  experiments, benchmarks, and full-scale validation before running them.
- Preserve reproducible experiments: hypothesis, parameters, dataset versions, commands,
  environment, results, and conclusions, as applicable. Do not invent measurements.
- Formalize requirements as behavior stabilizes. Do not prematurely lock experimental
  interfaces or implementation decisions.
- Choose independent review and additional verification by actual risk, not file or line
  count; an iteration is not automatically a review checkpoint.
- Run the smallest sufficient checks. Reuse valid evidence, not stale or unexecuted checks.
  Report limitations honestly and never claim a check passed without running it.
- Preserve stricter project requirements for security, data integrity, and irreversible
  operations. Exploration is not an exemption from safeguards or explicit gates.

## Authority and principles

Project `AGENTS.md` and explicit user requirements take precedence over this skill and agent
role defaults. If a required role, approval, or check is unavailable, disclose the blocker;
never silently substitute evidence. Do not use the full workflow for explanations, research
without edits, or an obvious one-line change. Follow the project's language and toolchain;
Python-only tools such as pytest and Ruff do not apply to unrelated projects.

Among correct, secure implementations satisfying the confirmed requirements, prefer the
simplest maintainable option. Use YAGNI, stdlib and native features first; do not add an
unrequested dependency, abstraction, or speculative feature. Preserve user changes; inspect
Git status and actual diff before editing. Never delete data, reset changes, commit, or push
without authorization. Cite real evidence and distinguish assumptions from facts.

Communicate in the user's language. All `spec/` artifacts, use cases, scenarios, decisions,
risks, and diagram labels are Russian; preserve technical identifiers and commands. Code
identifiers and comments are English unless project policy says otherwise. If an existing
spec tree uses another language, ask before mixing or migrating it.

## Stages 0–1 — objective, maturity, and risk

Inspect relevant code, tests, project instructions, configuration, and current changes.
State the goal, constraints, success criteria, existing evidence, and assumptions. Ask only
material questions not answered by the repository. Protect security, permissions, data
integrity, destructive operations, compatibility, and rollback where applicable. For an
uncertain algorithm, ask about the research goal and bounds rather than inventing a result.

Select two independent axes:

- **Exploration:** the effective algorithm, model, data processing, or approach is unknown.
  Iterate hypotheses and evaluate results without requiring a complete upfront specification.
- **Engineering:** the required behavior is sufficiently stable to implement and verify.
- **Quick:** obvious, local, reversible, low-risk change; usually no spec or delegation.
- **Standard:** bounded change or bug with a known design and limited risk.
- **Full:** material architecture or public-contract change, migration, critical data,
  security/trust boundary, concurrency, destructive operations, or material performance risk.

Choose verification and review from actual consequences, not the label alone. Escalate when
new trust boundaries, migration, irreversible effects, or unresolved behavior change risk.
Do not reinterpret an old state to bypass its pending approvals.

For a real technology choice, reuse the project's decisions; consult version-specific
Context7 documentation and official sources for the actual unknowns. A blocking question
that needs measurement may use an experiment; a second candidate is useful only when it
could affect the decision. Do not add dependencies without user approval. Details and
reproducibility guidance: `references/spike.md`.

## Stage 2 — minimal plan, specification, and approval

Prepare the smallest plan that captures scope and non-goals, risk/safeguards, relevant
success criteria, test strategy and ownership, applicable machine checks, review if needed,
and experiment budget or rollback where relevant. Identify independent QA ownership for
authorization/security-sensitive behavior, critical data integrity, destructive operations,
or project policy. Otherwise the implementer may author tests with independent expected
results. Do not require a scenario matrix except for complex contracts or critical logic.

For Exploration, present and explicitly obtain approval of the goal, boundaries, criteria,
and safety constraints before implementation, even in Quick. Leave unsettled hypotheses
open; record and preserve the experiment as it evolves. For Engineering Standard/Full,
obtain explicit approval of material decisions and the plan before source changes; a
complete spec is not a mechanical precondition unless project policy requires it. Quick
engineering needs approval when a material decision or project policy requires one. Silence
is not approval. Return material scope, approved behavior, public-contract, or safety-boundary
changes to the user before implementing them.

Specify stable behavior proportionally to complexity and project policy. When a declarative
change spec is useful or required, use `references/spec-format.md`: Russian `intent.md`,
capability deltas, decisions and technical rules as applicable. Do not manufacture a full
spec for an unresolved hypothesis. A stabilized delta must be structurally valid and consistent
with the code; select only scenarios that genuinely need automated traceability. Existing
critical/major specs without a selection retain their historical traceability rules. Read
`references/spec-format.md` before writing any spec file: it carries what the checker enforces.
In `standard`/`full` the checker requires `spec/rules.md` and `spec/changes/<change>/decisions.md`
even when a change adds none — write the stub lines `- новых правил нет` and
`- вопросов по бизнес-логике не возникало`. It finds a selected scenario by the text key `uc4s1`,
`uc-4-s1`, `uc_4_s1` or `UC-4.S1` inside a file whose path contains `test` (any `.rs` file), so
put the key in the test itself.

Use the Pi controller: initialize or switch a task with `pipeline_state` (independent `track`
and `mode`), and obtain the actual UI confirmation for an approved plan or spec through
`request_approval`. For engineering, pass the full plan as `plan`, not a bare request
or a reference to earlier chat. Exploration still supplies `goal`, `boundaries`, and
`success_criteria`. Review the exact version shown in the dialog before implementation.
A currently running Pi must `/reload` before it can use a changed
extension or skill; do not claim a live runtime was updated until this actually happened. The
controller is discipline, not a sandbox. Approval fields, legacy states, and what controller
checks do not verify: `references/pi-controller.md`.

## Executable scenarios in stages 2–6

For stable business scenarios use the executable profile when requested or present.
Use references/scenario-contract.md and workflows/scenario-development.md.
Every selected Gherkin example requires independent QA and an immutable reviewed contract
before implementation (references/test-generation-contract.md). Capture RED for new behavior.
Use workflows/specification-update.md for contract changes and workflows/regression-verification.md
to turn review findings into permanent examples. Inspect references/traceability-contract.md
and references/observability-contract.md when diagnosing runs. At verification follow
references/acceptance-contract.md in addition to the ledger. A text identifier cannot replace execution.

Advance the controller from `requirements` to `architecture`. After the required approvals,
call `pipeline_state` with `action=advance` and confirm `stage=implementation` **before**
editing application code. Advance to `verification` after implementing the change.

## Stage 3 — implementation and experiments

Select the verification strategy in `references/testing.md`: test-first for known stable
contracts, bug fixes, and critical logic; test-after for changing interfaces with a known
outcome; experiment-first for an unknown research result. Test the public behavior and
essential invariants rather than internals; mocks belong primarily at external system
boundaries. Expected results come from the specification, a validated reference dataset,
independent calculation, or a reference implementation, never from the implementation output;
do not weaken assertions to get green. Independent QA owns assertions in its assigned scope; a
wrong assertion may be corrected only with contract/oracle evidence and a recorded reason.

Keep experiments when useful for reproducibility and develop them iteratively; a successful
implementation may become production code after the applicable engineering verification.
Protect source data, isolate destructive operations, and respect permissions and budgets.
Use a subtraction pass to remove unnecessary code and dependencies without removing safety.

Direct execution is the default. Delegate only when authorized and useful; keep one writer per
checkout, isolate parallel writers, and give each a bounded task and the standing rules
(`references/standing-rules.md`). Select language-specific implementation agents where
appropriate. Independent reviewers are read-only, have no shell/write/edit tools, and receive
actual requirements, diff, tests, and factual check results — not author justification.
Never claim an agent or review ran unless it did. A missing required independent QA/reviewer
is a blocker, not permission to pretend it was independent.

## Stage 4 — verify behavior and machine checks

Cover essential algorithm/business logic, mathematical invariants, data-loss paths, known
regressions, and the principal use case for a material change. Choose material boundaries by
risk; a public end-to-end check may cover helpers without one test per function. For research,
select only the useful methods (`references/testing.md`).

Run the relevant project test, formatter, type-checker, linter, and other applicable commands;
discover the actual commands from the project rather than inventing them. Use Ruff and the
project's pytest commands for Python when applicable. Record exact commands, exit codes and
actual passed/failed/skipped counts. A declared required check must pass regardless of risk
mode. For delegated implementation, the lead inspects the actual
diff, verifies claims, and independently runs the relevant tests and at least one applicable
machine check. Direct lead runs are evidence without ceremonial repetition.

Reuse evidence only if source, tests, configuration, dependencies, environment and command
scope are unchanged and known. Revalidate after changed or uncertain inputs. For shared behavior
changes or before release, run the full suite when justified; otherwise use the relevant subset.
Report unknown or unavailable evidence instead of describing it as green.

## Stage 5 — review and final verification

Select independent review and early checkpoints by risk or project policy. In particular,
security boundaries, critical data and irreversible changes require the appropriate independent
scrutiny. Do not independently review every exploratory iteration. A stable result receives
review when its risk or the project requires it. Follow `references/review-contract.md`; if a
required review cannot be bound to an actual baseline, disclose the limitation rather than
inventing a commit or report.

An absent test is a defect only when it leaves a material required behavior/risk unverified.
The lead must resolve or escalate critical/major findings before acceptance; a controller check
is not acceptance. Minor/nit findings are disclosed for user choice, except logged trivial
cosmetic corrections. Three unsuccessful fix/review cycles on one scope require escalation.
Preserve evidence of what was actually reviewed and retest after changes; a review of an old
diff does not cover a new one.

Reconcile user intent, any approved spec, implementation, selected tests and results; perform
an applicable end-to-end smoke check for material changes. Measure an agreed performance budget
with the recorded environment and representative workload. Merge a spec delta only after user
acceptance, using `scripts/spec_merge.py` and preserving project policy.

## Stage 6 — evidence and ledger

For nontrivial work, record applicable gate names in the first `scope` note of
`.pi/gates.jsonl`, and use `pipeline_gate` or `scripts/run_gate.py` to execute commands and
record the real exit, command, task, slice, actor, and counters. Append successes and failures;
a later passing run closes a failure. Declared non-coverage gates must pass in every risk mode;
coverage never blocks. A missing or stale required result is not a pass.

Use `pipeline_check` and `scripts/check_gates.py` for the ledger, and
`scripts/spec_check.py --change <change> --require-traceability` when a spec exists. That
command runs in the default `--mode standard`, which fails without `spec/rules.md`, the change's
`decisions.md` and a capability delta; `--mode quick` checks a present spec without requiring
them. The checker validates selected scenario identifiers and legacy traceability, not actual test
execution: verify actual test runs independently, and review results and data instead of
trusting a script. Ledger fields, slice semantics, spec-check triggers, legacy states, and
source-identity limits: `references/gates-and-ledger.md`.

## Final report and escalation

Report the completed change, chosen maturity/risk, key decisions and any preserved experiment;
state exact checks, results and counts, actual reviewers, outstanding findings and limitations.
Include scenario-to-test mapping when it matters. Report coverage, mutation, benchmark or smoke
only if actually run. Identify missing required evidence, unimplemented requirements, and any
spec merge or commit actually performed. Do not claim time or token savings without measurement.

Stop and escalate unresolved material ambiguity, a required change to approved scope/behavior,
a critical/major dispute, exhausted review cycles, unavailable required verification, or risk of
data loss, corruption, or security violation. Give the concrete blocker and evidence.

### Optional TypeSpec profile

If the target project declares `contracts: typespec-python-v1`, read the [TypeSpec profile](references/typespec-profile.md). Use the same independent scenario approval for the frozen input and artifact manifest. Generate the SDK only in implementation; verify it without rewriting. Keep data oracles in the project tests. Do not require the API tools in legacy scenario projects.
