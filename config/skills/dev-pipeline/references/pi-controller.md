# Pi controller mechanics — reference for dev-pipeline SKILL.md Stages 2 and 5

The controller records state and approvals; it is discipline, not a sandbox.

## Task state and approval (Stage 2)

- `pipeline_state` initializes or switches a task with two independent fields: `track`
  (`exploration` or `engineering`) and `mode` (`quick`, `standard`, or `full`). Restoring a
  saved task does not require a new `track`.
- Use `pipeline_state(action=request_approval, kind=plan, plan="…")` to show and approve
  the full engineering plan, including for `kind=plan_and_spec`. Exploration instead uses
  the existing nonblank `goal`, `boundaries`, and `success_criteria`, all shown together.
  The dialog uses plain text, up to 4,000 characters and 40 lines (LF, spaces instead of
  tabs, no control or invisible formatting characters). Pi rejects invalid input without
  opening a dialog instead of truncating it. Pi's terminal dialog uses ↑/↓ to page
  and Enter on the last page to approve (Esc cancels). RPC receives the full message.
- Before implementation, a different submitted plan clears the old plan approval even
  if you cancel the review. The controller records the digest and submission ID, not
  the plan text, and rejects answers to superseded dialogs. To revise a plan after
  implementation starts, use a new task; the controller does not rewind the stage.
- Existing version-2 states keep their saved approvals and their current stage rules
  (including combined approval without a `track`). Submitting the first versioned plan
  writes v3, so a Pi process still using the older controller cannot approve it. A v2
  timestamp is not approval for newly submitted text. Reload older Pi sessions before
  resuming a v3 task. Spec-only and scenario approvals do not use the `plan` parameter.
- A currently running Pi must `/reload` before it can use a changed extension or skill. Do
  not claim a live runtime was updated until this actually happened.

## Source changes and concurrent tools

During `requirements` and `architecture`, Pi permits direct `edit` and `write` only inside
`spec/` and `tests/` without symlinks. Prepare the acceptance tests there. Wait for
`stage=implementation` before changing application files by any means. The hook does not
intercept arbitrary shell commands. For scenario projects, the transition also compares
the current project fingerprint with the one recorded at freeze. If it differs, inspect
the changes and restore the reviewed baseline or repeat QA and approval as appropriate.

Scenario calls in one Pi process share a per-project queue with gates and state changes.
Independent reads can be submitted together. Wait for dependencies such as a completed
run before freezing evidence. A task switch during a running gate is refused. A lock held
by another process still requires checking the active controller before retrying.

## Controller checks are not acceptance (Stage 5)

- `pipeline_check` checks the structure of review reports, not their verdicts; `advance` does
  not check review reports at all. Neither replaces manual acceptance: the lead resolves or
  escalates findings.

## Scenario tools

Explicit activation also enables validate_spec, list_scenarios, get_scenario, generate_scenario_test, run_scenario, get_scenario_trace, analyze_impact, check_spec_drift, get_scenario_code, generate_regression_test, freeze_scenarios and verify_acceptance. The optional [TypeSpec profile](typespec-profile.md) adds generate_api_client and check_api_client. Use id=SC-n and bug=BUG-n where needed. Tools use the current task and PI_SCENARIO_PYTHON (default python3). pipeline_check checks drift. The final advance runs verify when the project has a scenario config, lock or feature directory. Keep using the ledger.

In scenario projects dispatch QA at architecture once required approvals are recorded. Keep implementation agents blocked until the transition. In architecture call freeze_scenarios (existing entries are SC-n=reason). Then use request_approval with kind=scenarios to review the candidate in Pi. Do not nest the freeze in pipeline_gate; it uses the same project lock. A changed lock invalidates approval. The controller checks ready before implementation and verify before done. For external CI use the independently reviewed digest as specified in acceptance-contract.md.
