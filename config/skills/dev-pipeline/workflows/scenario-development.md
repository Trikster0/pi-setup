# Scenario first

1. Confirm boundaries and define requirements, UCs and tagged outcomes. Run validate_spec. Review alternative outcomes, rules and omissions.
2. At architecture obtain the required plan and spec approvals. Assign independent QA to write bindings before implementation.
3. Run each case. Confirm RED for new behavior or explain the existing baseline. Freeze the candidate with freeze_scenarios in Pi (or scenario.py freeze outside Pi); pass existing: ["SC-n=reason"] for independently confirmed behavior. Follow references/acceptance-contract.md for independent approval of the exact digest.
4. Advance to implementation, keep QA inputs unchanged and use analyze_impact for local feedback. Refactor once GREEN.
5. Review the diff, inspect actual operations and verify all scenarios. Show the explorer and disclose any limitations.

When the [TypeSpec profile](../references/typespec-profile.md) is enabled, register raw exchanges during QA, independently approve the combined lock, and call generate_api_client only during implementation. verify_acceptance checks the source, artifact, compatibility and HTTP evidence without regenerating over the working tree.
