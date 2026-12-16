# Traceability and impact

Use list_scenarios and get_scenario to navigate requirements and invariants. Each run records the test, feature SHA-256, commit when available, input hash, active delta, effective Markdown, contract and environment fingerprints. Declare relevant runtime variables in environment_keys in spec/scenarios.yaml. Only a combined digest is recorded. Update environment for external services, fixture images or data revisions.

traceability.json links requirements, UCs, scenarios, defects, invariants, tests, traces, locations and files. The links list includes dependency edges. The dependencies list preserves a file-only view. A successful approved verify replaces the impact baseline.

analyze_impact compares file hashes, function bodies, reverse imports and observed callers. Python uses AST with top-level functions and methods. Rust uses Tree-sitter with top-level functions, mod declarations and local crate paths. Symbol filtering requires observed calls. Unknown paths, incomplete analyses, global configuration or Rust workspaces fall back to broader checks. Dynamic dispatch, generated code and uninstrumented calls can leave gaps. Impact is a local prioritization aid. Always verify all scenarios before acceptance.
