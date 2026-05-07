---
name: report
description: Сгенерировать динамический отчёт (md/html/pdf/csv) по своим данным.
risk: low
---

# Скилл `report`

Использует Jinja2-шаблоны из `templates/reports/` и поисковый индекс памяти.

## Виды отчётов

- `daily` — сводка по дню (заголовок, summary, список наблюдений).
- `topic` — пробивает тему по `memory.db` пользователя и подставляет хиты.
- `custom` — произвольный шаблон Jinja2.

## Примеры

```bash
# Дневной отчёт PDF
python /work/scripts/build-report.py daily \
  --user "$OPENCLAW_USER_ID" --format pdf \
  --title "Сводка 06.05" \
  --summary "Цены на х/к лист стабильны." \
  --items '[{"title":"ММК","summary":"-1% w/w","source":"https://metalinfo.ru/ммк"}]'

# Поиск по теме + CSV для Excel
python /work/scripts/build-report.py topic \
  --user "$OPENCLAW_USER_ID" --format csv --topic "ferrosplav 2026Q1"
```

## Куда пишутся файлы

- `workspace/users/<user>/exports/<kind>-<UTC>.<ext>` — версионированный файл.
- `workspace/users/<user>/exports/latest.<ext>` — копия последнего, на которую
  смотрит кнопка «Скачать последний отчёт» в UI.
