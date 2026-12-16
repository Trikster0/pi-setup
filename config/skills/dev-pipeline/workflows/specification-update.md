# Changing a contract

Inspect the affected IDs and prior trace. Present changed behavior and obsolete requirements explicitly. Use the existing Markdown delta workflow and update feature and YAML sources in Git. Review removed coverage, weakened assertions and fixture changes separately. QA refreshes the tests, collects evidence and freezes the candidate before independent approval. Revalidate every scenario on the accepted tree. Never reuse an earlier pass after the code, spec, environment, runner or tests change.
