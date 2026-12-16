# Scenario first

1. Confirm boundaries and define requirements, UCs and tagged outcomes. Run validate_spec. Review alternative outcomes, rules and omissions.
2. At architecture obtain the required plan and spec approvals. Assign independent QA to write bindings before implementation.
3. Run each case. Confirm RED for new behavior or explain the existing baseline. Freeze the candidate. Follow references/acceptance-contract.md for independent approval of the exact digest.
4. Advance to implementation, keep QA inputs unchanged and use analyze_impact for local feedback. Refactor once GREEN.
5. Review the diff, inspect actual operations and verify all scenarios. Show the explorer and disclose any limitations.
