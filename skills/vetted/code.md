---
name: code
description: Сгенерировать новый Python-скрипт через OpenCode и сохранить в свой workspace.
risk: medium
---

# Скилл `code`

Прокси к OpenCode-сервису. OpenClaw делает не само-кодинг внутри своего
рантайма — он просит специализированный сервис `opencode` написать код, а
полученные файлы кладёт в `workspace/users/<user>/scripts/` и регистрирует
запись в `registry.json`.

## Когда использовать

- Нужен повторяемый процесс (парсер, агрегатор, конвертер).
- Нужен скрипт-обёртка вокруг существующих инструментов (`browse.py`,
  `recall.py`, `export.py`).
- НЕ используется для одноразовых ответов и заметок — для них есть `recall --add`.

## Запуск

```bash
python /work/scripts/opencode_run.py \
  "Напиши Python-скрипт parse_metalinfo.py, который парсит секцию /news \
   через scripts/browse.py и сохраняет последние 20 заголовков в JSON-файл \
   в workspace/users/$OPENCLAW_USER_ID/research/." \
  --user "$OPENCLAW_USER_ID" \
  --register-as parse_metalinfo.py \
  --register-desc "Парсер ленты metalinfo.ru через реальный браузер."
```

## Изоляция

OpenCode пишет только в `cwd`, а `cwd` строго равен
`/workspace/users/<user>/scripts/`. Чужие директории не смонтированы и не
доступны. Полученный файл попадает в `registry.json`, чтобы агент потом
помнил, что у него уже есть.
