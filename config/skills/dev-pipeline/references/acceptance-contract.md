# Scenario Gate

The QA author prepares bindings at architecture after the required plan and spec approvals. Use `run SC-n` for each example on the same input tree. Inspect the failed assertion for new behavior. For an existing working case supply a passing baseline and an explicit explanation of the independent oracle.

```bash
python3 "$SCRIPTS/scenario.py" run SC-001 --change "$TASK"
python3 "$SCRIPTS/scenario.py" run SC-002 --change "$TASK"
python3 "$SCRIPTS/scenario.py" freeze --change "$TASK" --existing "SC-001=исходный баланс проверен независимым расчётом"
python3 "$SCRIPTS/scenario.py" review --change "$TASK"
```

Here SC-002 must have a failing assertion in Then. For an all-new set omit --existing. Repeat that flag for every existing case. Verify the reason for RED and the sensitivity of the baseline. A skip, missing step or runner error cannot establish RED. Keep the candidate spec/scenarios.lock.json in the diff. Review removed IDs and never reuse retired IDs.

In Pi, request `pipeline_state(action=request_approval, kind=scenarios)` for independent human review. Only the UI confirmation records the reviewed SHA-256 for the current task. The controller checks `ready` before implementation. Use the same task and `--pi` for ledger commands. Pi state is local workflow evidence. The CI trust boundary is the independently administered PI_SCENARIO_APPROVAL value outside the change.

In standalone use, the reviewer provides the approved SHA-256 from review through PI_SCENARIO_APPROVAL. Never derive it automatically from the lock being tested. Protect the gate scripts, dependency files, workflow and approval variable. Never run freeze in CI. A changed candidate needs new evidence and approval.

Declare scenarios in the ledger. Run the full verify gate before acceptance. pipeline_check checks drift and the final transition to done executes verify. After an accepted delta is merged and archived, repeat the baseline and approval process against the accepted tree. Archive reports and verification from the same run. Retired artifacts move to .pi/scenario-archive. Legacy projects keep the prior ledger and spec rules.
