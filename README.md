# pi-setup

Обвязка агента [pi](https://github.com/badlogic/pi-mono): настройки, субагенты,
скиллы и расширения, которые я использую. Поднимается на новой машине или VPS
одной командой.

## Что внутри

```
config/                     зеркало ~/.pi/agent
  settings.json             пакеты, терминал, лимиты субагентов (timeoutMs = 2 ч)
  AGENTS.md                 глобальные инструкции агента
  memory.md                 накопленные заметки по окружению
  sandbox.json              политика песочницы
  agents/*.md               10 субагентов (architect, review-*, qa, worker, ...)
  skills/dev-pipeline/      скилл риск-ориентированного процесса + python-скрипты
  extensions/dev-pipeline/  расширение: состояние задачи, гейты, guard диспатча
  extensions/pipeline-graph/
  extensions/subagent/config.json
  prompts/dev-pipeline.md   шаблон команды /dev-pipeline
Dockerfile                  образ с pi + обвязкой
docker-compose.yml          интерактивный запуск, ./workspace + том для сессий
install.sh                  установка без Docker
.env.example                переменные провайдера litellm
```

Чего здесь нет и почему:

- `auth.json` — ключи провайдеров, вводятся на каждой машине заново;
- `trust.json` — абсолютные пути конкретной машины, генерируется сам;
- `sessions/`, `npm/`, `bin/`, `web-search-cache/` — кэш и состояние, не конфиг;
- `skills/archify` (24 МБ) — сторонний скилл, ставится отдельно из upstream.

## Docker

```bash
cp .env.example .env        # заполнить LITELLM_BASE_URL и LITELLM_API_KEY
docker compose build
docker compose run --rm pi  # TUI внутри контейнера
```

`./workspace` монтируется в `/workspace` — это рабочая директория pi.
Сессии и служебное состояние живут в томе `pi-state` (`/state`).
Файлы, созданные внутри контейнера, принадлежат root: если мешает, запускайте
`docker compose run --rm --user "$(id -u):$(id -g)" pi` и держите `./workspace`
доступным этому пользователю.

## Без Docker

```bash
./install.sh                # PI_VERSION=1.5.0 по умолчанию
```

Скрипт ставит пакет `@earendil-works/pi-coding-agent` глобально, копирует
`config/` в `$PI_CODING_AGENT_DIR` (по умолчанию `~/.pi/agent`), предварительно
сохранив существующий каталог в `*.bak.<timestamp>`, и пересоздаёт симлинк
`node_modules` для расширения `dev-pipeline`.

npm-пакеты расширений (`pi-subagents`, `billion-context`, `pi-lens`, ...) не
копируются: они перечислены в `settings.json → packages` и ставятся при первом
старте `pi update --extensions`.

## Как это используется

Инструменты `pipeline_*` и скилл `dev-pipeline` по умолчанию выключены.
Включаются явным запросом: `/dev-pipeline`, `/skill:dev-pipeline` или фразой
«работай по dev-pipeline». Остальная работа идёт без накладных расходов процесса.

## Исполняемые сценарии P0–P3

Профиль подключается в целевом проекте через `spec/scenarios.yaml`. Для прежних спецификаций `UC-n.Sm` установка пакетов и миграция не нужны.

| Учебный проект | Что проверяет |
| --- | --- |
| [python](examples/python) и [rust](examples/rust) | Одна операция пополнения счёта на двух языках |
| [shipping](examples/shipping/spec/features/shipping.feature) | 2999, 3000 и 3001 ₽: только в первом случае доставка платная. Регрессия `BUG-101` на самой границе |
| [inventory](examples/inventory/spec/features/inventory.feature) | Шесть сценариев резервирования: повтор заявки, конфликт количества, ошибки и два разных заказа. Проверяются порядок операций, отсутствие списаний при отказе и переходы остатка |

Для проверки первого примера из корня pi-setup выполните:

```bash
export SCRIPTS="$PWD/config/skills/dev-pipeline/scripts"
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r "$SCRIPTS/scenario-requirements.txt"
export PI_SCENARIO_PYTHON="$VIRTUAL_ENV/bin/python"
cd examples/python
export PI_SCENARIO_APPROVAL="$(cat ../approvals/python.sha256)"
python "$SCRIPTS/scenario.py" validate
python "$SCRIPTS/scenario.py" verify
python "$SCRIPTS/scenario.py" serve
```

Откройте напечатанный адрес на 127.0.0.1. В Scenario Explorer можно найти сценарий, увидеть требования, шаги, длительности и вызовы, запустить его повторно. Локальный сервер запускает тесты проекта, поэтому используйте его только в доверенном каталоге. Без сервера откройте `reports/scenario-report.html` для просмотра. Для Allure выполните `npx --yes allure@3.22.1 generate reports/allure-results -o reports/allure`. Публикуйте артефакты только после проверки тестовых данных.

Для Rust нужен стабильный Cargo. Перейдите из корня pi-setup в `examples/rust`, задайте `export PI_SCENARIO_APPROVAL="$(cat ../approvals/rust.sha256)"` и выполните `verify`. Для всех учебных проектов в репозитории есть заранее подготовленные контрольные хеши. Они предназначены только для демонстрации. Первый запуск Rust скачает зависимости Cargo.

Python и Rust записывают OpenTelemetry spans. Проверка инвариантов считает операции приложения. Если есть только тестовые шаги, инвариант остаётся неподтверждённым. Реализация Rust показывает передачу контекста и экспорт трассы в [тестовом адаптере](examples/rust/tests/scenarios/main.rs). [Контракт наблюдаемости](config/skills/dev-pipeline/references/observability-contract.md) описывает поля спанов и ограничения.

### Доставка и склад

После установки зависимостей выше вернитесь в корень pi-setup. Для каждого примера запустите полный набор и проверьте актуальность результатов:

```bash
(
  set -e
  for project in shipping inventory; do
    cd "examples/$project"
    export PI_SCENARIO_APPROVAL="$(cat "../approvals/$project.sha256")"
    python "$SCRIPTS/scenario.py" verify
    python "$SCRIPTS/scenario.py" drift
    cd ../..
  done
)
```

Ожидается 3/3 и 6/6 сценариев, соответственно 1/1 и 5/5 инвариантов, в обоих случаях `drift: 0`. Отчёт каждого проекта лежит в `reports/scenario-report.html` внутри его каталога.

- **Доставка.** В копии проекта замените `total >= 3000` на `total > 3000` в `src/shipping.py`. Повторный `verify` отметит ошибку только в `SC-102`. Проверки по обе стороны порога эту ошибку не обнаруживают.
- **Склад.** В каталоге `examples/inventory` после проверки выполните `PI_SCENARIO_APPROVAL="$(cat ../approvals/inventory.sha256)" python "$SCRIPTS/scenario.py" trace SC-202`. Две заявки с одним номером должны вызвать две проверки и один резерв. В `SC-206` номера разные, поэтому резервов два и остаток проходит через 3 → 1 → 0. Пример моделирует последовательные запросы к одному товару в памяти, не конкурентные транзакции.
- **Через Pi.** В отдельной копии примера попросите: «Работай по dev-pipeline, только проверь готовый пример. Создай задачу, проверь спецификацию, перечисли сценарии, запроси подтверждение текущего сценарного контракта, выполни verify_acceptance и check_spec_drift. Код и тесты не меняй». Сверьте предложенный SHA с файлом в `examples/approvals/` перед подтверждением.

В `spec/scenarios.lock.json` сохранены результаты **до** исправления: `SC-102`, `SC-202` и `SC-204` падали на проверке результата. Исходники примеров уже исправлены. Для новой задачи в Pi исходный прогон и согласование проводят заново.

### Подключение проекта

1. Используйте Python 3.11+ с зависимостями из `scenario-requirements.txt`. Для Python добавьте в это окружение зависимости приложения. После обычной установки pi путь к скриптам находится в `$PI_CODING_AGENT_DIR/skills/dev-pipeline/scripts` (обычно `~/.pi/agent/skills/dev-pipeline/scripts`). Запустите Pi с `PI_SCENARIO_PYTHON`, указывающим на Python окружения. Docker содержит окружение для Python. Для Rust в контейнере понадобится также собственный Rust toolchain.
2. Возьмите за основу пример своего языка. Запишите требования, UC, Gherkin и инварианты по [формату](config/skills/dev-pipeline/references/scenario-contract.md). Исключите `/reports/` и `/verification/` из Git. Включите в Git исходные контракты, тесты, lock-файлы. Если UC записан в дельте, добавляйте `--change <task>` ко всем командам.
3. Укажите в `spec/scenarios.yaml` параметры окружения, влияющие на поведение, например `environment_keys: [PAYMENT_MODE, REGION]`. В отчёт входит общий хеш. Версии внешних сервисов и данных учитывайте через `environment`. Для активной дельты передавайте `--change <task>` во всех командах.
4. После согласования плана на стадии architecture QA проверяет `validate`, использует `generate SC-001` для недостающих шагов и запускает `run SC-001` для каждого сценария. Для нового поведения нужен воспроизводимый отказ на assertion в Then. Для существующего нужен исходный PASS и пояснение, откуда взят ожидаемый результат.
5. QA выполняет `freeze` до изменения бизнес-кода. Для каждого уже работающего сценария добавьте `--existing "SC-001=исходный баланс проверен независимым расчётом"`. Команда `review` показывает доказательства, выведенные из обращения ID и SHA-256 файла `spec/scenarios.lock.json`. Изменение проверок требует повторного согласования.
6. В Pi используйте `pipeline_state` с `action=request_approval` и `kind=scenarios`. Подтверждение в интерфейсе привязано к текущей задаче и точному хешу. Для команды журнала из Pi используйте `verify --change <task> --pi`. Для отдельного CLI и CI рецензент передаёт одобренный хеш через `PI_SCENARIO_APPROVAL`. Не вычисляйте это значение из проверяемой версии в CI.
7. `ready` проверяет допуск к реализации, `impact` выбирает локальные проверки, `verify` повторяет весь набор, `drift` проверяет актуальность. Доступны также `list`, `get SC-001`, `code SC-001`, `trace SC-001`, `regression SC-002 --bug BUG-012`. Ненулевой выход verify блокирует приёмку. Выведенные из обращения ID остаются в lock, их старые трассы перемещаются в `.pi/scenario-archive`.

### Конечный граф поведения

`scenario.py verify` автоматически проверяет все модели из `spec/scenarios.yaml` после проверки lock/одобрения. Новый профиль требует модель **каждого UC**, независимо от `runner`; прежний контракт без `profile` и без `models` совместим. Отсутствие профиля само по себе не определяет возраст проекта.

```yaml
runner: python # либо rust; модель и явный адаптер остаются Python
profile: behavior-graph-v1
environment: local-v1
models:
  UC-001:
    model: models/account.py
    adapter: models/adapter.py
    limits: {states: 1000, transitions: 10000} # значения по умолчанию
```

Пути заданы от корня проекта и должны вести в `models/`. Модель задаёт `INITIAL`, конечный список `ACTIONS` и `RULES` со стабильными `id`, чистыми `when(state, action) -> bool` и `apply(state, action) -> (answer, next_state)`. Все значения — JSON без NaN/Infinity; Python tuple допустим только как внешняя пара результата `apply`. Модель не импортирует приложение и не использует его ответы как эталон. Адаптер предоставляет `create()`, `apply(app, action)` и `snapshot(app)`; снимок соответствует наблюдаемой проекции модели.

BFS перебирает действия в порядке объявления, проверяет пропуски/пересечения/недостижимые правила и пределы. Каждый переход проигрывается на новом приложении по одному кратчайшему пути до его исходного состояния. Отчёт `verification/models/<UC>.json`, манифест, `reports/consistency-report.json` и HTML сохраняют статус и первый контрпример. `drift` отклоняет отсутствующий, устаревший или неуспешный результат; `verify` выполняет модели заново. При наличии хотя бы одной объявленной модели весь каталог `models/` входит в контракт lock/одобрения; без объявленных моделей даже существующий `models/` не меняет прежний отпечаток контракта. `freeze` и `ready` запуска модели не требуют.

**Только доверенные проекты:** модель и адаптер выполняются как обычный Python с правами пользователя, без sandbox и тайм-аута произвольного кода. Пределы ограничивают граф, а не зависший вызов. Это проверка конечной модели и выбранных путей, а не доказательство всех историй, конкурентности или корректности самой модели. Примеры: [inventory](examples/inventory/models/stock.py) и [реальный Rust через CLI-мост](examples/rust/models/adapter.py).

### GitHub Actions

[Проверка pi-setup](.github/workflows/scenarios.yml) запускает все четыре учебных проекта и негативные проверки. [Переиспользуемый workflow для прикладного проекта](.github/workflows/scenario-project.yml) проверяет код вызывающего репозитория. После публикации pi-setup замените оба `<SHA>` одним и тем же 40-значным хешем проверенного коммита. Если требуются зависимости Python, передайте путь к файлу через `requirements`. Для дельты можно передать `change`.

```yaml
name: Scenario Gate
on: [push, pull_request]
permissions:
  contents: read
jobs:
  scenarios:
    uses: Trikster0/pi-setup/.github/workflows/scenario-project.yml@<SHA>
    with:
      pipeline_repository: Trikster0/pi-setup
      pipeline_commit: <SHA>
```

Репозиторий с workflow должен быть доступен вызывающему проекту. Назначьте независимого владельца переменной GitHub Actions `PI_SCENARIO_APPROVAL`, защитите изменения workflow и тестов через ревью и сделайте проверку обязательной в правилах ветки. Эти настройки находятся в GitHub. Локальное состояние Pi доступно для записи пользователю и не заменяет контроль на сервере.

Для Pi действуют прежние команды активации. `pipeline_check` проверяет актуальность, а переход в done выполняет полный verify. [Описание процесса](config/skills/dev-pipeline/workflows/scenario-development.md) и [правила приёмки](config/skills/dev-pipeline/references/acceptance-contract.md) дополняют журнал проверок.
