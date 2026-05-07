---
name: browse
description: Открыть URL в реальном (не headless) Chromium и сохранить HTML/скриншот.
risk: low
---

# Скилл `browse`

Используется для парсинга сайтов через настоящий браузер (Xvfb-Chromium внутри
контейнера `browser`). Это **не** headless: можно подключиться к noVNC по адресу
`http://localhost:7900` и увидеть, что делает сессия.

## Когда вызывать

- Сайт сильно зависит от JavaScript / блокирует обычный `fetch`.
- Нужен скриншот.
- Нужны куки / форма логина / пагинация (всё это делается на следующих шагах
  через тот же `webdriver.Remote`).

## Как вызывать

```bash
python /work/scripts/browse.py "https://пример.рф/news" \
  --user "$OPENCLAW_USER_ID" \
  --proxy "$SQUID_PROXY" \
  --screenshot workspace/users/$OPENCLAW_USER_ID/cache/snap.png
```

Параметры:

- `--user` — берётся из переменной окружения `OPENCLAW_USER_ID` контейнера,
  определяет, в чью `cache/` папку писать.
- `--proxy` — обычно `http://squid:3128`. В режиме `SQUID_MODE=open` squid
  пропускает любые домены (кроме приватных подсетей); в режиме `whitelist` —
  только из `config/squid/whitelist.txt`.
- `--remote` — адрес Selenium hub, по умолчанию `http://browser:4444/wd/hub`.

## Изоляция

HTML сохраняется в `workspace/users/<user>/cache/<slug>.html`. Доступа в файлы
другого пользователя у скилла нет — соответствующая директория не смонтирована.
