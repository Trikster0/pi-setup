# Observability

In Python the adapter opens OpenTelemetry scenario and step spans. Application spans inherit that context. The profiler records local synchronous calls. Propagate context explicitly to workers and remote processes. Python tests use a fresh bytecode cache for each scenario.

The Rust example installs a test-only OpenTelemetry SDK exporter and a scenario context around Cucumber. Instrument business functions with the OpenTelemetry API. Write Cucumber JSON to SCENARIO_RESULT and the finished span array to SCENARIO_SPANS. Use kind scenario for the single SC root, step for BDD steps and operation for business spans. Include the trace ID, span ID, parent, start_ns and duration_ns. Set component, code.file.path, code.function.name and code.line.number to link operations to source. Use state.from and state.to for a transition. The runner checks trace membership. Without this exporter only Cucumber steps are available.

Only operation spans count toward executable invariants. No operation telemetry means insufficient evidence, even for forbidden-event checks. Mermaid reflects observed interactions. Allure receives one current result per scenario and includes the gate verdict. Avoid secrets and personal information in names, test data, diagnostic logs and span attributes.
