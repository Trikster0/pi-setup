# Executable scenario contract

Use one permanent `SC-n` per observable example. Keep the same ID across renames and moves. Never recycle removed IDs. Add a new example for a distinct outcome. A scenario-enabled project keeps these sources in Git.

* `spec/scenarios.yaml` selects `runner: python` or `runner: rust` and an explicit `environment: integration-v1`. List relevant variable names in environment_keys, for example `environment_keys: [PAYMENT_MODE, REGION]`. Bump the environment identifier when external fixtures, service images or data change.
* `spec/requirements.md` declares each covered requirement once as `## REQ-001 Описание`. Keep descriptive domain notes and ADRs in Markdown.
* An effective UC block contains `- **Gherkin**: SC-001, SC-002` in place of inline scenarios and Автотесты. Keep the actor, goal, guarantees, priority and normal delta/base rules. Pass `--change <task>` when using a delta. Only the UC references go through spec_merge. Review feature and rule changes directly in the same Git diff.
* In `spec/features/*.feature` use English Gherkin keywords and Russian text. Put one SC tag, one UC tag, one or more REQ tags and any applicable INV tags on each Scenario. Every example is mandatory. The portable profile is plain Scenario with Given, When and Then in that order. Split outlines into individually tagged examples. Do not mix the legacy inline format and Gherkin in one UC.
* `spec/invariants.yaml` maps INV IDs to executable rules. Use `{}` when none apply. All declared requirements and invariants must have scenario links.

```gherkin
Feature: Пополнение счёта
  @REQ-001 @UC-001 @SC-001 @INV-001
  Scenario: Пополнение на пять рублей
    Given на счёте десять рублей
    When поступает пять рублей
    Then на счёте пятнадцать рублей
```

```yaml
INV-001:
  required: [Пополнение]
  forbidden: [Повторное списание]
  count: {Пополнение: 1}
  before: [[Проверка, Пополнение]]
  transitions: [[ожидает, проведено]]
```

Include only relevant checks. Order compares the first occurrence of each event. A transition requires a single span with both state attributes. Review alternative outcomes, contradictory rules, omitted requirements and observable assertions independently.

## Flow Atlas

Pass `--atlas MODEL.yaml` to `scenario.py verify`, `run SC-n`, `drift` or `serve`. The usual Scenario Explorer links to the standalone `reports/scenario-atlas.html`. This is an optional view, not an approval or a gate. Keep the visual model outside the verified project (or account for it in the snapshot). Rebuild after input changes; the HTML is a snapshot, not a live feed. With `serve --atlas`, both pages refresh on a rerun in that server, not when another process writes reports with different source permissions.

See [order-flow.yaml](../../../../examples/order-flow.yaml) for a working model:

* `nodes` use `actor`, `state`, `decision` or `action`. Define the same directed edges in `positions.wide` and `positions.small`; each edge is `[from, to, SVG path]` with optional label, x, y. Coordinates, stages and edges are authored, not inferred from calls.
* `entities.*.path` lists visits in order. A bare node uses its optional `link`; `node:link` overrides that visit only. Repeated visits can point to different steps. Selecting a node outside this path does not change the path or claim the entity took that branch.
* A link names a `case`, its `rule`, a one-based `step` counting from Given, and the exact action text in `when`. The default project is the current one. For another verified project pass `--atlas-project NAME=DIR` and use `project: NAME` in its links. The existing manifest must match that project's current snapshot. Separate projects do not establish a shared execution trace.
* Only a passed current run can expose operations. The ordered step spans must match the spec, and each operation must be a direct child of the selected step in the same trace. No inferred mapping from names, state transitions or timing. Traces without step parents stop at the scenario. An operation needs a function attribute and one matching observed call location to reach code. Reuse across scenarios is scenario-level evidence, not line coverage.

The export includes the visual model, selected requirements, action text, operation labels and state values, trace identifiers, function locations and related scenario IDs. Use anonymized examples and review the file before sharing. Source text is **off by default**. Repeat `--atlas-source FILE` only for individual Python files safe to export. The report can include up to 40 lines of each matched function from those files; a previous exported file is not erased by running without `--atlas`.
