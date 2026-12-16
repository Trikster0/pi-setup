# Spec format: use cases instead of task lists

Use a declarative spec when stable behavior, complexity, or project policy justifies it;
Exploration does not require a full spec for an unresolved hypothesis. Formalize outcomes
as they stabilize. These rules govern a spec when one is created, not every task.

The spec says **what must hold** — not what to do next. The unit is one **use case** (UC):
an actor, a goal, the observable outcome that proves it, and the minimum outcome every run
must produce. Work items (slices, tasks, checklists) are not artifacts: order is derived from
the spec, and progress lives in the todo tool for the duration of a run only.

## Layout

| Path | Holds |
|---|---|
| `spec/<capability>.md` | Current truth: every UC of one capability, merged and accepted. |
| `spec/rules.md` | Technical requirements `R-n`: the standing contract (exit codes, platform, data, budgets), when applicable. |
| `spec/decisions.md` | Journal of business-logic answers `D-n`, append-only when used. |
| `spec/constraints.md` | Optional cross-cutting constraints (security, data, performance budgets). |
| `spec/changes/<change>/intent.md` | Why this change exists and what was rejected. |
| `spec/changes/<change>/<capability>.md` | The delta for one capability: `ADDED` / `MODIFIED` / `REMOVED` blocks. |
| `spec/changes/<change>/decisions.md` | Journal of this change; appended to `spec/decisions.md` at acceptance when used. |

`<change>` is the pipeline task id. A change touches as many capabilities as it needs; each
delta file is named after the capability it edits. Never edit `spec/<capability>.md` by hand
while a change is open — write the delta instead, so the history of intent survives.

`intent.md` sections: `## Зачем` (the problem and who feels it), `## Решение` (the approach
in 3–10 lines), `## Отвергнутые варианты` (what else was considered and why not), `## Границы`
(explicitly unchanged behavior), `## Открытые вопросы` (or "нет"). Anywhere in the change
files, an unresolved point is marked `[НУЖНО УТОЧНЕНИЕ] <question>`; the marker blocks spec
approval and `spec_check.py` fails on it. When the answer arrives, the marker is deleted and
the answer written in its place — the journal entry is what proves it was asked.

## Technical requirements: `spec/rules.md`

A rule belongs here when it (1) binds, (2) is not a scenario, and (3) can be checked:
exit codes, stdout/stderr split, output schema, platform and dependency limits, encodings
and input formats, resource budgets, privacy boundaries, message language and shape,
backward compatibility of names and codes.

```markdown
## R-2 Коды возврата CLI
- **Требование**: 0 — успех, 1 — ошибка аргументов, 2 — ошибка ввода. Менять только через дельту.
- **Проверка**: тест `r2_exit_codes` / `pytest -q` / `не проверяется: <причина>`
- **Источник**: change `csv-stats`                          (optional)
```

Rules are edited in place, not through deltas: they are the project's contract, not a
change's proposal, and the `Источник` line names the change that introduced the rule. If a
change truly adds none, the file carries the single line `- новых правил нет`.

## Business-logic answers: `decisions.md`

One entry per question that was actually answered by a human. The `## Ответ` is what the
code and the deltas must agree with; `## Почему` keeps the reasoning that a diff cannot show.

```markdown
## D-1 Что считать числовой колонкой
- **Вопрос**: в колонке часть ячеек — текст. Пропустить колонку или отказать?
- **Ответ**: отказать с номером строки; колонка без единого числа пропускается.
- **Почему**: молча выбросить половину строк — напечатать правдоподобную неправду.
- **Кто и когда**: пользователь, 2026-11-28                            (optional)
- **Влияет на**: UC-1.S1, UC-2.S3                                        (optional)
```

`spec/changes/<change>/decisions.md` collects the answers of one change; `spec_merge.py`
appends them to `spec/decisions.md` (an id already present is never duplicated) and adds
`Источник: change \`<id>\``. Old entries are never rewritten. When an answer cancels an
earlier one, the new entry carries `- **Заменяет**: D-n` (optional); the journal stays
append-only and the later entry wins when two conflict. If nothing was asked, the
change file carries `- вопросов по бизнес-логике не возникало`.

## Delta grammar

```markdown
## ADDED UC-4 Выставление счёта
## MODIFIED UC-3 Отправка счёта
- **База**: 7a0dfc89a4b2
## REMOVED UC-2 Старый экспорт
- **Причина**: заменён выгрузкой в бухгалтерию (UC-9)
```

- `ADDED` for a UC id absent from `spec/<capability>.md`. A reused id is an error, not a
  replacement: two requirements under one id become unmaintainable.
- `MODIFIED` for an existing id: the whole block is replaced, and the block must carry
  `- **База**: <hash>` — the first 12 hex digits of sha256 of the current block in
  `spec/<capability>.md`; `spec_check.py` prints the value it expects. This binds the delta
  to the text its author read: when the block changed after the delta was written, both
  scripts refuse the delta instead of overwriting the newer requirement. The field stays in
  the delta and never reaches `spec/<capability>.md`.
- `REMOVED` deletes the block; it carries `Причина` instead of the UC fields.
- The delta is the only place where a requirement may be added, changed, or dropped.

## UC block

```markdown
## ADDED UC-4 Выставление счёта
- **Критичность**: critical
- **Актор**: бухгалтер
- **Цель**: выставить счёт клиенту за оказанные услуги
- **Гарантия успеха**: клиент получил PDF счёта, а счёт в статусе `sent`
- **Минимальная гарантия**: счёт сохранён в статусе `draft`, повторная отправка не дублирует его
- **Предусловия**: клиент существует; сумма > 0                (optional)
- **Инварианты**: сумма счёта не меняется после отправки        (optional)
- **Автотесты**: UC-4.S1, UC-4.S2
### Сценарии
- UC-4.S1 клиент и сумма корректны → счёт создан, отправлен, статус `sent`
- UC-4.S2 SMTP недоступен → счёт остаётся `draft`, ошибка видна пользователю
- UC-4.S3 письмо доставлено → PDF открывается в почтовом клиенте; не тестируется: нет доступа к целевому почтовому клиенту
```

| Field | Rule |
|---|---|
| `Критичность` | `critical` \| `major` \| `minor`. Informs review depth and legacy traceability. |
| `Автотесты` | `нет` or comma-separated scenario IDs of this UC selected for automated traceability. Omit only to preserve legacy rules. |
| `Актор` | Who gets the outcome. Not "the system" unless it really is system-to-system. |
| `Цель` | Why the actor wants it, in the actor's words. |
| `Гарантия успеха` | Observable end state on the happy path. |
| `Минимальная гарантия` | The weakest acceptable outcome when it goes wrong: no data loss, no duplicate, visible error. This is the field that prevents accidental data loss. |
| `Сценарии` | At least one line `- UC-x.S<n> <condition> → <observable outcome>`. |
| `База` | Only in `MODIFIED`: hash of the current block in `spec/<capability>.md`, printed by the checker when it is missing or stale. |

Each scenario ID is unique within its UC. `spec_check.py` rejects a missing arrow or a blank
outcome; the reviewer checks that the outcome can actually be observed. Prefer outcomes over
steps: «статус `sent`», not «вызвали сервис отправки». Given/When/Then is fine as an ordering
inside one line; the arrow still has to name the result.

## Traceability

In a new UC, `Автотесты` explicitly selects only scenarios whose risks require automated
traceability: `нет` or a comma-separated list such as `UC-4.S1, UC-4.S2`. Each listed ID
must be unique and belong to an existing scenario in that UC. Unknown, repeated, empty, or
malformed IDs are rejected, even when traceability is not requested. For a selected scenario,
`--require-traceability` requires the ID in a test; an unselected scenario does not require a
machine trace. A scenario waiver does not override an explicitly selected test.

For legacy UCs without `Автотесты`, the existing rule remains: `critical`/`major` scenarios
require a test identifier or a reason on that scenario line (`; не тестируется: <причина>`);
`minor` scenarios have no mandatory trace. No migration of untouched specs is required.

Accepted identifier spellings include `uc4s1`, `uc-4-s1`, `uc_4_s1`, and `UC-4.S1`. The
scanner searches test-path `.py`, `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs` and all `.rs` files,
excluding `spec/`, `.pi/`, `spike/`, `node_modules/`, and build output. It searches text, not
executed test definitions: a matching comment or filename is not proof that an assertion ran.
Inspect selected tests and their actual execution separately. A scenario-to-test matrix is
useful for complex contracts or critical logic, not mandatory for every scenario.

## Commands

```bash
python3 scripts/spec_check.py --change <id> --mode full        # structure + delta/base + rules/decisions
python3 scripts/spec_check.py --change <id> --mode quick --check-existing-project-files  # validate present rules/decisions
python3 scripts/spec_check.py --change <id> --project-rules-only  # present rules without a ready change spec
python3 scripts/spec_check.py --change <id> --require-traceability  # + scenario→test (from verification on)
python3 scripts/spec_check.py --change <id> --effective # the spec as it will read after acceptance
python3 scripts/spec_check.py --change <id> --allow-open-questions  # spike/exploration only
python3 scripts/spec_merge.py --change <id> --dry-run  # show the merge
python3 scripts/spec_merge.py --change <id>            # apply: ADDED appended, MODIFIED replaced, REMOVED dropped, decisions appended
python3 scripts/spec_check.py --selftest
python3 scripts/spec_merge.py --selftest
```

`--mode` defaults to `standard`: the standalone checker requires `spec/rules.md`, the change's
`decisions.md`, and a delta in `standard`/`full`; `quick` checks a present spec without imposing
those extra files; by default it does not validate `spec/rules.md` or the change's `decisions.md`.
`--check-existing-project-files` validates either file when present without requiring it.
The extension uses `quick` with this flag for a present new-track spec and keeps the prior mode
behavior for legacy states. It skips validation when a new-track change directory does not exist; Exploration
also skips it when the directory has no capability delta. A present invalid delta fails and
`intent.md` is required when the checker runs. The lead remains responsible for applicable
project requirements and for independently validating any draft files that matter.

`spec_merge.py` builds the whole merge in memory and refuses on any conflict, so a stale
`MODIFIED` leaves `spec/` untouched. It deletes nothing: after a successful merge
`spec/changes/<change>/` stays on disk and the script prints a reminder to remove it. Remove
the directory yourself once the merge is accepted (git history is the archive); a leftover
directory can be checked or merged again, though the `База` binding and the `ADDED`/`REMOVED`
checks refuse a second application.

## What a spec is not

- Not a task list: no "step 1, step 2", no file-by-file plan, no estimates.
- Not a design document: mechanism belongs in code and in the change's `intent.md`.
- Not a test plan: tests are named after scenarios, not enumerated in the spec.
- Not a changelog: history lives in `changes/` until acceptance, then in git.
- Not a meeting log: `decisions.md` records answers that changed behavior, one entry each,
  not every exchange of the discussion.

## Review and acceptance

When a spec is used, summarize material behavior changes and boundaries for approval; use
`--effective` when it helps inspect a complex delta. Before merging a delta, name the
requirements of the touched UCs that became redundant and either drop them through
`REMOVED`/`MODIFIED` in the same delta or state that there are none: the spec keeps the
minimum set of current, stable and material requirements. A selected reviewer compares the
delta, intent, code and material risks, and checks that selected tests genuinely exercise the
behavior.
An unselected scenario is not a defect by itself. The lead merges only after user acceptance
and all applicable non-coverage gates pass.

## Executable profile

When spec/scenarios.yaml is present, follow [scenario-contract.md](scenario-contract.md). A new executable UC replaces inline scenarios and Автотесты with one field `- **Gherkin**: SC-001, SC-002`. Keep the existing delta and base binding. Run the separate scenario validator before approval and the acceptance gate before merge. Legacy inline UCs may coexist in the same project.
