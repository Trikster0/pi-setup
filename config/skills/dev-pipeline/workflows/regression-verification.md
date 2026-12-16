# Regression from review

Record the finding, its BUG-n, expected effect and minimal public reproduction. Add a permanent SC-n to the correct UC with @BUG-n @regression and applicable REQ/INV tags. Use generate_regression_test with that SC and BUG to draft bindings. QA reuses existing steps and supplies missing oracles. Confirm a failing assertion against the affected revision, then freeze, fix and verify the full suite. Retain the example. Track unresolved risks even when no executable reproduction exists.
