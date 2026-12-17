# TypeSpec в dev-pipeline: обработка письма

Изолированный пример профиля [`typespec-python-v1`](../../config/skills/dev-pipeline/references/typespec-profile.md). Реальный синхронный Python SDK вызывает loopback HTTP; SQLite содержит только синтетические записи. `X-Tenant` различает тестовые записи, это **не** аутентификация.

`spec/contracts/main.tsp` → OpenAPI 3.0 → `generated/email_pilot_client` и DTO. Сервис не импортирует SDK. `SC-401` проверяет первичный приём, `SC-402` два реальных вызова с перезапуском процесса, `SC-403` отказ на пустом ID без записи. По тесту отдельное соединение с хранилищем проверяет количество задач, ключи и сохранённый `taskId`. Дополнительные тесты проверяют конкурентные попытки, конфликт содержимого, временный тестовый дубликат при валидном HTTP и переходы `pending`/`processed` до парсинга DTO.

## Повторить в отдельной копии

Из каталога примера после установки закреплённых инструментов из [документации](../../config/skills/dev-pipeline/references/typespec-profile.md):

```sh
export PI_TYPESPEC_RELEASE=first-release  # только для этого синтетического первого выпуска
cli=../../config/skills/dev-pipeline/scripts/scenario.py
python "$cli" validate
python "$cli" run SC-401
python "$cli" run SC-402
python "$cli" run SC-403
python "$cli" freeze \
  --existing 'SC-401=первичный приём подтверждён чтением SQLite' \
  --existing 'SC-402=один результат после перезапуска подтверждён чтением SQLite' \
  --existing 'SC-403=некорректное письмо не оставило записей'
python "$cli" review
```

После независимого просмотра и одобрения выставьте полученный от проверяющего SHA в `PI_SCENARIO_APPROVAL`. Следующий `codegen --implementation` в готовом примере ничего не перепишет, если дерево уже совпадает.

```sh
python "$cli" ready
python "$cli" codegen --implementation
python "$cli" codegen-check
python "$cli" verify
python "$cli" drift
```

Проверка из репозитория без создания рабочего lock: `python -m pytest -q config/skills/dev-pipeline/tests/test_typespec_profile.py`. Она создаёт отдельные стенды, тестовые одобрения и отказы, включая намеренный RED на `Then`, устаревший импорт, правку SDK без перезаписи, сохранение последней успешной приёмки и совместимое обновление с прежним SDK. В этом примере нет пользовательского или CI-одобрения реального приложения.

Проверки самого тестового сервиса: из каталога примера выполните `PYTHONPATH="$PWD:$PWD/generated" python -m unittest -v test_pilot test_persistence`. Они включают откат между двумя записями и повтор после потери HTTP-ответа уже после commit. Схема хранения в примере не изменяется; отдельной миграции здесь нет.
