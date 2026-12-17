# Профиль TypeSpec → OpenAPI → Python

Подключайте только для Python HTTP/JSON-проектов. Без профиля остаются прежние команды, зависимости и формат lock. Рабочий пример: [`examples/typespec-codegen`](../../../../examples/typespec-codegen/README.md).

## Входы и инструменты

1. В `spec/scenarios.yaml`: `runner: python` и `contracts: typespec-python-v1`. В `spec/contracts/main.tsp` один `@service`, явный уникальный `@operationId` для каждой операции. Доступны `@typespec/http`, `@typespec/openapi` и локальные относительные импорты `.tsp` внутри `spec/contracts/`. Конфиг компилятора, сторонние emitters, проектный JavaScript, сетевые импорты и внешние `$ref` не загружаются.
2. В `spec/contracts/profile.yaml`: `package: my_api_client`, затем `release: first-release` или `release: update` с `baseline_id: v1`. Это выбор ветки процесса, а не само одобрение выпуска. Для первого выпуска независимый владелец передаёт `PI_TYPESPEC_RELEASE=first-release`. Для обновления вместо него доверенная среда предоставляет `PI_TYPESPEC_BASELINE` (абсолютный путь к опубликованному OpenAPI JSON **вне** проверяемой копии) и `PI_TYPESPEC_BASELINE_SHA256` (его отдельно подтверждённый SHA-256). Для каждого существующего `operationId` нужен положительный пример `baseline: true` для прежнего клиента. Базовый Python-клиент пересобирается из зафиксированного артефакта тем же генератором и действительно вызывает тестовый сервис; произвольный код из старого релиза не запускается.
3. Все API-сценарии лежат в `spec/features/api/` и получают ровно один прямой, регистрозависимый тег `@OP-operationId` рядом с `@SC`, `@UC` и `@REQ`. Для каждой операции нужен положительный HTTP-пример. В остальном Gherkin и инварианты не изменились.
4. Закреплённые инструменты установите в рабочей среде, не в проектном коде: `npm ci --prefix "$SCRIPTS/typespec-tools" --ignore-scripts --no-audit --no-fund`. В том же Python-окружении, где работает Scenario Gate, установите `scenario-requirements.txt` и отдельно `typespec-tools/requirements.lock` с `--only-binary=:all: --require-hashes`. Для `release: update` нужен `oasdiff 1.45.0` в PATH (для Linux x86_64 есть скрипт `typespec-tools/install-oasdiff-linux.sh <новый каталог>` с закреплённым SHA-256). Набор проверен с Node 24.24.0 и Python 3.12.16; чтобы использовать один lock в разных средах, держите версии и результат генерации одинаковыми. В Pi укажите этот Python в `PI_SCENARIO_PYTHON`.

## HTTP-обмены и бизнес-результат

Один `tests/scenarios/http-cases.yaml`, ключи ровно по API-сценариям. Операция, метод и шаблон маршрута берутся из тега и схемы; реальные значения пути и параметров берутся из примера. Пример объявления:

```yaml
SC-402:
  # Для update добавьте baseline: true к положительным примерам прежнего API.
  exchanges:
    - request:
        path: /emails
        headers: {X-Tenant: A}
        body: {id: E-7, subject: Synthetic enquiry}
      status: 200
      equals: {/status: processed}
      nonempty: [/taskId]
```

Дополнительно доступны `request.query` (скаляры и списки), `absent` (JSON Pointer), `request_error: {code: minLength, path: /id}` для отрицательного примера с конкретным 4xx. Укажите **все** обмены по порядку, включая повторы и отказы. `nonempty` требует непустую строку; `absent` отличает отсутствие от `null`. Эти утверждения не закрывают дополнительные свойства всего ответа.

Проверяйте реальный HTTP-путь в шагах pytest-bdd. Для `run` на стадии QA передавайте синхронный `httpx2.Client(trust_env=False)` в `scenario_http.attach_raw(transport)`; SDK ещё может не существовать. При `SCENARIO_HTTP_CLIENT=sdk` вызовы с положительным примером идут через сгенерированный `Client` и `scenario_http.attach_sdk(client)` **до** парсинга; намеренно некорректный запрос можно отправлять через raw hook. Проверка не доверяет подставленным ожидаемым ответам: сопоставляет метод, маршрут, известные заголовки, вход, статус, media type и ответ с утверждёнными примерами. Адаптер отказывает до отправки за пределы буквального loopback (`127.0.0.1` или `::1`); этот режим не песочница для произвольных проектных тестов. Поднимайте отдельный процесс с тестовым хранилищем. В отчёт идут только номера обменов, статусы и безопасные причины, не тела или заголовки. Сравнение ответа с БД, число строк, транзакции и проверка миграций по-прежнему принадлежат обычным шагам `Then` и инвариантам проекта.

## Тот же цикл одобрения

- `validate` и отдельные `run SC-n` не публикуют SDK. Для нового поведения нужен RED на утверждении `Then` при подтверждённом HTTP. Для уже работающего поведения объясните `--existing SC-n=…`.
- `freeze` (`freeze_scenarios` в Pi на стадии architecture) дважды независимо собирает OpenAPI и SDK в scratch и записывает снимок в прежний `spec/scenarios.lock.json`. `review` показывает OP, основание RED/PASS, проверенные обмены, отпечатки входов и ожидаемые файлы. Утвердите **этот** SHA через `pipeline_state` (`kind=scenarios`) или предоставьте его в `PI_SCENARIO_APPROVAL` из доверенной среды. `ready` проверяет актуальность, а в Pi ещё и неизменность исходного дерева QA. Изменение импортированной модели, QA, опций или базового OpenAPI требует нового `run → freeze → review → approve`.
- Только в `implementation` используйте `generate_api_client` в Pi или `scenario.py codegen --implementation` в standalone. Standalone сначала запишите SDK на том же исходном дереве, которое одобрил QA, затем правьте код. Храните `generated/openapi.json` и каталог клиента в Git. Перезапись неизвестных файлов запрещена. Если замена прервалась, проверьте `.pi/typespec-codegen.pending.json` и сохранённый комплект, восстановите ожидаемое дерево и только затем снимите вручную журнал неоконченной замены.
- `check_api_client`/`codegen-check` не меняет сгенерированные файлы. `verify` выполняет ту же проверку, полный набор сценариев настоящим SDK (при обновлении также базовым), и повторно сверяет снимок перед публикацией. Отказ не уничтожает `verification/contract-accepted.json` и последнюю успешную базу. `drift` проверяет, что доказательство относится к текущему коду и одобрению; отсутствие полноценного verify не может быть успехом.

`scenario-project.yml` включает инструменты только для данного профиля. Установите `PI_SCENARIO_APPROVAL` независимо от PR. Для обновления используйте защищённые переменные `PI_TYPESPEC_BASELINE_REVISION` (полный SHA прежнего опубликованного коммита), `PI_TYPESPEC_BASELINE_FILE` (относительный путь к OpenAPI в нём), `PI_TYPESPEC_BASELINE_SHA256`; CI копирует артефакт из доверенного checkout вне проверяемого проекта. Для первого выпуска используйте `PI_TYPESPEC_RELEASE=first-release` без baseline. CI не вызывает `freeze`, не вычисляет собственное одобрение и не генерирует поверх дерева.
