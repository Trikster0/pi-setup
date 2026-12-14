# Gate ledger and spec checks — reference for dev-pipeline SKILL.md Stage 6

## Ledger (`.pi/gates.jsonl`)

- Record applicable gate names in the first `scope` note: `applicable: tests, ruff`.
- `pipeline_gate` or `scripts/run_gate.py` executes the command and records the real exit,
  command, task, slice, actor, and actual counters. Append successes and failures; a later
  passing run closes a failure.
- Slice `0` means task-global; a declared mutation gate requires its task-global result.
- Explicitly declared non-coverage gates, including mutation and smoke, must pass in every
  risk mode. Existing coverage rows, even red, never block; never declare coverage mandatory
  or use a coverage threshold. A Standard/Full scope containing only coverage emits a warning
  about missing required gates, not a failure.
- Quick without a ledger and without declared gates may proceed.
- Source-identity binding based on Git does not cover untracked files; absent Git identity is
  not proof of a current diff. A missing or stale required result is not a pass.

## Spec checks

- `scripts/check_gates.py --mode <mode> --task <task>` validates the ledger.
- With a spec, `scripts/spec_check.py --change <change> --require-traceability` validates
  selected scenario identifiers and legacy traceability, not actual test execution; verify
  actual test runs independently.
- An Exploration or new Engineering task without a spec does not need fictitious artifacts.
  Exploration with no delta, including a draft containing only intent or decisions, skips the
  change-spec check; a delta triggers it.
- For new tracks with no ready spec, an existing `spec/rules.md` is still checked on its own;
  its absence does not block, and draft change files are not checked.
- With a spec, the controller uses `--mode quick --check-existing-project-files`, which
  validates existing `spec/rules.md` and change `decisions.md` without requiring either file;
  the lead must enforce applicable project requirements independently.
- Existing legacy states retain their prior spec rules.
- The scripts are evidence checks, not a substitute for reviewing results and data.
