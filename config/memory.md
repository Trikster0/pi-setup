# Memory (global user preferences) — обновлено 2026-11-25

## Рабочие директивы пользователя (действуют постоянно)
- Работать по dev-pipeline для нетривиальных задач; TDD-цикл: qa пишет падающий тест (RED с верной причиной), потом worker минимально до GREEN (m01573).
- После каждого слайса — короткий отчёт о сделанном (m01573).
- Не спрашивать «что фиксить» и «продолжать ли» — фиксить всё относящееся к задаче, продолжать непрерывно (m00552, m02054). Исключение: явные команды «останови» (m02521) — после них ждать «продолжай».
- Ограничение: не менять поведение прошлого (pre-existing) кода; микроправки gitignore/docs допустимы как «не поведение» (решение «A» в S2).
- Модели субагентов — из ~/.pi/agent/settings.json, диспетчеризовать ПО ИМЕНИ агента без model-override (m01717). На 2026-11-24: architect/worker/qa = deepseek-flash (low/high по ролям), review-arch/review-tests/review-sec = mimo-v2.6-flash (medium). deepseek-flash кидает 402 «Insufficient Balance» — сообщать, не переключать молча (m00471).
- Коммиты/пуш — только по явной авторизации.

## Уроки харнесса
- pi-lens LSP резолвит miniconda base, НЕ backend/.venv проекта → «Import could not be resolved» для pytest/bs4/structlog = документированный false-positive (доказательство: backend/.venv/bin/python -c "import ...", гейты зелёные). Старые pytest-exit advisory игнорировать.
- Утилиты: pytest/ruff через backend/.venv (в корневом .venv только ruff 0.17.4 — ложные findings); run_gate.py живёт в ~/.pi/agent/skills/dev-pipeline/scripts/.
- subagent workflow: хост срезает блоки ```js после tool-calls — передавать скрипт через options:{script:...}; tasks[].task_id неподдерживаемое поле; таймаут субагента 7200s (options.timeoutMs для длинных прогонов).
- dev-pipeline только по явному запросу: скилл помечен `disable-model-invocation: true`, инструменты `pipeline_*` регистрируются с `defaultActive: false` и включаются хуком `input` на `/dev-pipeline`, `/skill:dev-pipeline` или «работай по dev-pipeline».
- Компресс-сводки могут содержать ВЫДУМАННЫЕ события (б87/б88) — сверять с диском (файлы, mtime, ledger) прежде чем верить/рапортовать.
- mutmut 2.4.4: резюмируется через .mutmut-cache; повторять команду после таймаутов; исходники мутируются in-place — manifest shasum до/после.
