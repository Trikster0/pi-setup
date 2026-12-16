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

Профиль подключается в целевом проекте через `spec/scenarios.yaml`. Для прежних спецификаций `UC-n.Sm` установка пакетов и миграция не нужны. Готовые проекты лежат в [examples/python](examples/python) и [examples/rust](examples/rust). Для проверки первого примера из корня pi-setup выполните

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

Для Rust нужен стабильный Cargo. Перейдите из корня pi-setup в `examples/rust`, задайте `export PI_SCENARIO_APPROVAL="$(cat ../approvals/rust.sha256)"` и выполните `verify`. Для обоих примеров в репозитории есть заранее подготовленные контрольные хеши. Они предназначены только для демонстрации. Первый запуск Rust скачает зависимости Cargo.

Python и Rust записывают OpenTelemetry spans. Проверка инвариантов считает операции приложения. Если есть только тестовые шаги, инвариант остаётся неподтверждённым. Реализация Rust показывает передачу контекста и экспорт трассы в [тестовом адаптере](examples/rust/tests/scenarios/main.rs). [Контракт наблюдаемости](config/skills/dev-pipeline/references/observability-contract.md) описывает поля спанов и ограничения.

### Подключение проекта

1. Используйте Python 3.11+ с зависимостями из `scenario-requirements.txt`. Для Python добавьте в это окружение зависимости приложения. После обычной установки pi путь к скриптам находится в `$PI_CODING_AGENT_DIR/skills/dev-pipeline/scripts` (обычно `~/.pi/agent/skills/dev-pipeline/scripts`). Запустите Pi с `PI_SCENARIO_PYTHON`, указывающим на Python окружения. Docker содержит окружение для Python. Для Rust в контейнере понадобится также собственный Rust toolchain.
2. Возьмите за основу пример своего языка. Запишите требования, UC, Gherkin и инварианты по [формату](config/skills/dev-pipeline/references/scenario-contract.md). Исключите `/reports/` и `/verification/` из Git. Включите в Git исходные контракты, тесты, lock-файлы. Если UC записан в дельте, добавляйте `--change <task>` ко всем командам.
3. Укажите в `spec/scenarios.yaml` параметры окружения, влияющие на поведение, например `environment_keys: [PAYMENT_MODE, REGION]`. В отчёт входит общий хеш. Версии внешних сервисов и данных учитывайте через `environment`. Для активной дельты передавайте `--change <task>` во всех командах.
4. После согласования плана на стадии architecture QA проверяет `validate`, использует `generate SC-001` для недостающих шагов и запускает `run SC-001` для каждого сценария. Для нового поведения нужен воспроизводимый отказ на assertion в Then. Для существующего нужен исходный PASS и пояснение, откуда взят ожидаемый результат.
5. QA выполняет `freeze` до изменения бизнес-кода. Для каждого уже работающего сценария добавьте `--existing "SC-001=исходный баланс проверен независимым расчётом"`. Команда `review` показывает доказательства, выведенные из обращения ID и SHA-256 файла `spec/scenarios.lock.json`. Изменение проверок требует повторного согласования.
6. В Pi используйте `pipeline_state` с `action=request_approval` и `kind=scenarios`. Подтверждение в интерфейсе привязано к текущей задаче и точному хешу. Для команды журнала из Pi используйте `verify --change <task> --pi`. Для отдельного CLI и CI рецензент передаёт одобренный хеш через `PI_SCENARIO_APPROVAL`. Не вычисляйте это значение из проверяемой версии в CI.
7. `ready` проверяет допуск к реализации, `impact` выбирает локальные проверки, `verify` повторяет весь набор, `drift` проверяет актуальность. Доступны также `list`, `get SC-001`, `code SC-001`, `trace SC-001`, `regression SC-002 --bug BUG-012`. Ненулевой выход verify блокирует приёмку. Выведенные из обращения ID остаются в lock, их старые трассы перемещаются в `.pi/scenario-archive`.

### GitHub Actions

[Проверка pi-setup](.github/workflows/scenarios.yml) запускает оба примера и негативные проверки. [Переиспользуемый workflow для прикладного проекта](.github/workflows/scenario-project.yml) проверяет код вызывающего репозитория. После публикации pi-setup замените оба `<SHA>` одним и тем же 40-значным хешем проверенного коммита. Если требуются зависимости Python, передайте путь к файлу через `requirements`. Для дельты можно передать `change`.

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
