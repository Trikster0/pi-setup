# Pi controller mechanics — reference for dev-pipeline SKILL.md Stages 2 and 5

The controller records state and approvals; it is discipline, not a sandbox.

## Task state and approval (Stage 2)

- `pipeline_state` initializes or switches a task with two independent fields: `track`
  (`exploration` or `engineering`) and `mode` (`quick`, `standard`, or `full`). Restoring a
  saved task does not require a new `track`.
- Use `request_approval` and the actual UI confirmation for the approved plan or spec. An
  Exploration plan requires nonblank `goal`, `boundaries`, and `success_criteria`; the user
  sees all three in the confirmation.
- A legacy version-2 state without `track` keeps its old approval requirements.
- A currently running Pi must `/reload` before it can use a changed extension or skill. Do
  not claim a live runtime was updated until this actually happened.

## Controller checks are not acceptance (Stage 5)

- `pipeline_check` checks the structure of review reports, not their verdicts; `advance` does
  not check review reports at all. Neither replaces manual acceptance: the lead resolves or
  escalates findings.
