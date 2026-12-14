# Mutation testing — reference for dev-pipeline SKILL.md Stage 5

## Optional mutation testing

Mutation testing measures whether tests detect small behavioral changes, not merely whether
lines execute. Coverage can be high while tests fail to assert the actual result. Mutation
testing helps expose those weaknesses.

#### When to run

Mutation testing is off by default for every risk mode. Run it only when explicitly requested
by the user or required by project policy, after relevant ordinary tests and gates pass. Agree
scope and budget; log a required final check as `mutation` with `slice: 0`. Log actual runs
in the gate ledger; no per-use-case runs are required.

If the project already runs mutation testing in CI, accept the CI result only when it covers
the same commit/diff and uses the current tests. Otherwise rerun it.

#### Scope

- Mutate changed production modules and related critical business logic.
- Do not mutate the entire repository without a reason; this increases runtime and weakens the
  connection between results and the current task.
- Use the project's existing mutation tool configuration and test runner.
- Prefer `mutmut` when it is already installed or accepted by the project; `cosmic-ray` is
  acceptable if already used by the project.
- Do not invent configuration or commands for an unknown tool version. First inspect
  `mutmut --help`, the current `pyproject.toml`/`setup.cfg`, and documentation for that version.
- A typical `mutmut` run is `mutmut run`. For a narrow scope, the tool supports filtering by
  module/function name, for example `mutmut run "package.module*"`. Use the real project
  module name.
- Inspect results with `mutmut browse` or the selected tool's native report.

#### Preconditions

1. The ordinary test suite must pass before mutation testing begins.
2. Tests should be as deterministic as practical.
3. Know the working-tree state and mutation scope. Preserve the current diff and do not apply
   mutants directly to the working application version.
4. Explain mutation-scope exclusions (generated code, DTOs, declarative configuration, or
   demonstrably irrelevant sections). Do not exclude business logic merely to improve a score.

#### Classify results

Classify every relevant mutant:

- **Killed** — tests fail on the mutated version; the test suite detects the change.
- **Survived** — tests pass on the mutated version; this may indicate a test gap.
- **Equivalent** — the mutant does not change observable behavior in the valid domain; provide
  a concrete justification.
- **Timeout/error/inconclusive** — the result is not reliable; rerun, diagnose, or explicitly
  record it. It is neither killed nor survived.
- **Out of scope** — the mutant is in code demonstrably unrelated to the current change;
  record the reason.

For every applicable surviving mutant in changed business logic:
1. Inspect the mutation and identify the behavior it changes.
2. Identify the missing assertion or scenario.
3. Add a test for the expected behavior of the original implementation.
4. Confirm the new test passes against the original implementation.
5. Rerun targeted mutation testing and confirm the mutant is now killed.
6. Rerun ordinary tests and required machine gates.

A surviving mutant in changed business logic is `major` until it is killed, proven equivalent,
or brought to the user for an explicit decision. Do not automatically treat every surviving
mutant as a defect: equivalence must be demonstrated, and timeout/error is never a pass.

Do not impose a universal mutation-score threshold without project evidence. The primary
acceptance criterion is zero unexplained, applicable surviving mutants in changed business
logic. If the project already has a mutation-score policy, follow it and report its threshold.

#### Mutation-testing report

Include in the final report:
- tool and version;
- command and scope;
- total mutants;
- killed;
- survived;
- equivalent/excluded and reasons;
- timeouts/errors/inconclusive;
- mutation score, if calculated by the tool;
- surviving mutants addressed by new tests;
- exact results of the follow-up run.

If mutation testing cannot run (missing tool, unsupported environment, or prohibitive runtime),
do not fabricate a result. Record the blocker, partial scope, reason, and a concrete next step.
If explicitly required, the gate remains open until the user or governing project policy permits a deviation.

