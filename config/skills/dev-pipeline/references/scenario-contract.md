# Executable scenario contract

Use one permanent `SC-n` per observable example. Keep the same ID across renames and moves. Never recycle removed IDs. Add a new example for a distinct outcome. A scenario-enabled project keeps these sources in Git.

* `spec/scenarios.yaml` selects `runner: python` or `runner: rust` and an explicit `environment: integration-v1`.
* `profile: behavior-graph-v1` requires a Python behavior model and explicit adapter for every effective UC, including Rust. Declare `models: {UC-001: {model: models/account.py, adapter: models/adapter.py}}`; paths are project-root-relative inside `models/`. Optional positive integer `limits` default to `{states: 1000, transitions: 10000}`. `verify` automatically checks every declared model even without a profile. With no declared models, even an existing `models/` directory leaves the legacy contract hash unchanged; once any model is declared, all files in that directory enter the contract. See the repository README section «Конечный граф поведения» for the independent model/adapter API, replay guarantees and trusted-Python limitations.
* Configure external inputs explicitly. List relevant variable names in environment_keys, for example `environment_keys: [PAYMENT_MODE, REGION]`. Bump the environment identifier when external fixtures, service images or data change.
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
