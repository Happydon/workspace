---
name: skill-management
description: How agents author new skills safely.
risk: low
---

# Создание новых скиллов

Чтобы добавить свой скилл — положите `.md` файл в `skills/custom/_pending/`
(внутри контейнера это `/home/node/.openclaw/skills/custom/_pending/`).
Каждые 10 секунд сервис **skill-gate** проверяет файл валидатором и:

- при успехе — перекладывает в `_vetted/` (становится доступен сразу),
- при отказе — переносит в `_rejected/<UTC-timestamp>/` вместе с `<name>.audit.json`,
  где перечислены конкретные нарушения.

## Обязательная структура

```markdown
---
name: моё-имя-скилла
description: Что делает в одном предложении.
risk: low | medium | high
---

# Заголовок

Описание процедуры. Код только в python/bash блоках.
```

## Правила

Все запреты собраны в [`POLICY.md`](POLICY.md). Краткий чек-лист:

- Без `os.system`, `eval`, `exec`, `shell=True`.
- Никаких записей вне `/home/node/.openclaw/workspace/`.
- Никаких внешних HTTP-вызовов мимо `proxy-bridge` / `squid`.
- Без зашитых секретов, без `verify=False`.
- Размер файла <= 64 КиБ.
- `risk: high` принимается только при наличии записи ревьювера в `audit-log.md`.
