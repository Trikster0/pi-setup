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
