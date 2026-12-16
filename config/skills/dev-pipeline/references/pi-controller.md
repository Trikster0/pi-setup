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

## Scenario tools

Explicit activation also enables validate_spec, list_scenarios, get_scenario, generate_scenario_test, run_scenario, get_scenario_trace, analyze_impact, check_spec_drift, get_scenario_code, generate_regression_test and verify_acceptance. Use id=SC-n and bug=BUG-n where needed. Tools use the current task and PI_SCENARIO_PYTHON (default python3). pipeline_check checks drift. The final advance runs verify when the project has a scenario config, lock or feature directory. Keep using the ledger.

In scenario projects dispatch QA at architecture once required approvals are recorded. Keep implementation agents blocked until the transition. Use request_approval with kind=scenarios to review a frozen candidate in Pi. A changed lock invalidates approval. The controller checks ready before implementation and verify before done. For external CI use the independently reviewed digest as specified in acceptance-contract.md.
