---
name: export
description: Выгрузить данные пользователя в CSV / XLSX / PDF / Markdown.
risk: low
---

# Скилл `export`

Универсальный экспортер. Все вызовы ограничены своим `workspace/users/<user>/`.

## Подкоманды

- `md` — конвертирует один markdown-файл в pdf/html/md.
- `table` — конвертирует JSON-список в csv/xlsx/json.
- `docs` — собирает все `research/*.md` в один отчёт md/pdf.

## Примеры

```bash
# Объединить все заметки в PDF
python /work/scripts/export.py --user "$OPENCLAW_USER_ID" docs --format pdf

# CSV из JSON-списка для Excel
echo '[{"month":"2026-04","price":920},{"month":"2026-05","price":905}]' \
  | python /work/scripts/export.py --user "$OPENCLAW_USER_ID" table --format csv

# Markdown -> PDF
python /work/scripts/export.py --user "$OPENCLAW_USER_ID" md \
  --in research/ferrosplav-Q1.md --format pdf
```
