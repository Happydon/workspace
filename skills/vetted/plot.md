---
name: plot
description: Нарисовать график (line/bar/scatter) из CSV или JSON.
risk: low
---

# Скилл `plot`

Использует matplotlib (бэкенд `Agg`, без X-сервера). Сохраняет PNG, по флагу
ещё и SVG.

```bash
python /work/scripts/plot.py --user "$OPENCLAW_USER_ID" \
  --in workspace/users/$OPENCLAW_USER_ID/research/prices.csv \
  --kind line --x date --y price --title "Цены ГК"
```

Файл сохранится в `workspace/users/<user>/exports/plot-<UTC>.png`. Кнопка
«Скачать последний отчёт» ищет `latest.<ext>`, поэтому если хотите видеть
этот график как «последний», передайте `--out exports/latest.png`.
