# OpenClaw AI Workspace

Локальный стенд аналитика поверх OpenClaw + OpenCode + Gemini, с жёсткой
изоляцией пользователей, безопасным управлением скиллами и реальным (не
headless) браузером для парсинга.

## Содержание

- [Архитектура](#архитектура)
- [Быстрый старт](#быстрый-старт)
- [Управление пользователями](#управление-пользователями)
- [Режим squid (открытый / whitelist)](#режим-squid-открытый--whitelist)
- [Скиллы](#скиллы)
- [Память исследований](#память-исследований)
- [Отчёты, экспорт, графики](#отчёты-экспорт-графики)
- [Само-кодинг через OpenCode](#само-кодинг-через-opencode)
- [Структура](#структура)
- [Безопасность и оговорки](#безопасность-и-оговорки)

## Архитектура

```text
            ┌──── browser (selenium/standalone-chrome, non-headless, noVNC :7900)
            │
[user] ──► nginx (basic auth + cookie)
            │       ├──► openclaw-<user>  (один контейнер на пользователя)
            │       ├──► /opencode/  ──► opencode (HTTP API)
            │       └──► ui-fixes.js (скрывает выбор модели и tool-блоки)
            │
            ├──► squid (mode: open|whitelist)
            ├──► ssh-socks (профиль `geo`: SSH -D SOCKS5 на бастион)
            ├──► proxy-bridge (HTTP→CONNECT; при `OUTBOUND_PROXY` — цепочка до SOCKS)
            └──► llm-endpoint (socat → generativelanguage.googleapis.com)

State / files / skills / memory — изолированы по пользователю:
  state/<user>/agents
  workspace/users/<user>/{research,cache,scripts,exports}
  skills/custom/<user>/{_pending,_vetted,_rejected/<ts>}
  memory.db (per-user)   +   workspace/shared/index.db (общий read-only индекс)
```

## Быстрый старт

```powershell
# 1. Скопируйте .env.example → .env, проставьте GEMINI_API_KEY.
#    Если Google отвечает «User location is not supported», включите профиль geo:
#    скопируйте SSH-ключ в config/secrets/bastion_id_rsa, в .env — COMPOSE_PROFILES=geo,
#    BASTION_*, OUTBOUND_PROXY=socks5://ssh-socks:1080 (см. .env.example).

# 2. Сгенерируйте сертификат, тестовых пользователей, режим squid и поднимите
#    стек (по умолчанию seed-test создаст user1, user2):
powershell -ExecutionPolicy Bypass -File .\scripts\setup-local.ps1

# Альтернативы:
.\scripts\setup-local.ps1 -TestUsers 5
.\scripts\setup-local.ps1 -Users alice,bob
.\scripts\setup-local.ps1 -Rebuild
```

UI: <https://localhost>. Логин/пароль — в выводе скрипта (для тестовых
пользователей пароли детерминированные, выводятся в строчке `[test pw: ...]`).

Реальный браузер для парсинга смотрите через noVNC: <http://localhost:7900>.

## Управление пользователями

Источник истины — `config/users/users.yaml` (схема, в репо) +
`config/users/users.local.yaml` (секреты, в `.gitignore`).

Один скрипт делает всё:

```bash
# В контейнере openclaw-tools:
python scripts/users.py list

# Создать N тестовых пользователей (детерминированные пароли по state/users/.salt)
python scripts/users.py seed-test --count 3

# Подтянуть реальных из источника
python scripts/users.py import --from path/to/users.csv
python scripts/users.py import --from people.xlsx --source-format xlsx
python scripts/users.py import --from users.json

# Перевыпустить пароль
python scripts/users.py rotate alice

# Перегенерировать nginx htpasswd / docker-compose.override.yml /
# config/nginx/upstreams.conf / config/nginx/user-map.conf /
# gateway.auth.allowUsers + per-user директории
python scripts/users.py sync
```

Поля `password_source` в `users.yaml`/`users.local.yaml`:

| Значение                              | Что делает                                                |
|---------------------------------------|-----------------------------------------------------------|
| `test`                                | Детерминированный пароль HMAC(salt, id), для разработки   |
| `env:USER_<ID>_PASSWORD`              | Берётся из `.env` / окружения процесса                    |
| `file:state/users/<id>.bcrypt`        | Готовый bcrypt-хэш                                        |
| `vault:...`                           | Зарезервировано                                           |

`users.py sync` — идемпотентно. Запускайте после любых изменений реестра.

## Режим squid (открытый / whitelist)

Спецификация требует, чтобы агент мог открывать **любые** сайты. По умолчанию
squid работает в режиме `open` — пропускает любые домены, кроме приватных
подсетей (SSRF-guard оставлен).

```bash
# Переключить на ограниченный whitelist (Docker смотрит на SQUID_MODE в .env):
# выставьте SQUID_MODE=whitelist в .env, затем:
docker compose up -d --force-recreate squid
# опционально синхронизировать копию active.conf для справки:
python scripts/squid_mode.py whitelist

# Обратно в open:
# SQUID_MODE=open в .env, затем:
docker compose up -d --force-recreate squid
python scripts/squid_mode.py open
```

Файлы:
- [config/squid/squid.open.conf](config/squid/squid.open.conf)
- [config/squid/squid.whitelist.conf](config/squid/squid.whitelist.conf)

В Docker контейнер `squid` монтирует `squid.<SQUID_MODE>.conf` (по умолчанию
`SQUID_MODE=open` из `.env`). Скрипт `squid_mode.py` по-прежнему может
создавать `active.conf` как локальную копию для справки; на работу compose
это не влияет.

## Внешняя ссылка (HTTPS)

- **Прод**: именованный Cloudflare Tunnel — `CF_TUNNEL_TOKEN` в `.env`, затем
  `docker compose --profile tunnel up -d`. Публичный hostname задаётся в
  Zero Trust (в репозитории URL не хранится).
- **Временная ссылка** (trycloudflare.com): поднимите стек и сервис
  `docker compose --profile expose up -d`, затем возьмите URL из логов:
  `docker compose logs cloudflared-quick` (строка с `https://…trycloudflare.com`).
  Если в браузере **Cloudflare Error 1033**, edge не видит живой коннектор.
  Проверьте по порядку: **Docker / демон запущен**;
  `docker compose ps cloudflared-quick` — контейнер **Up** (иначе 1033/530);
  логи: `docker compose logs cloudflared-quick` (должны быть строки вида
  `Registered tunnel connection` и `protocol=http2`). После правок compose
  пересоздайте сервис: `docker compose --profile expose up -d --force-recreate cloudflared-quick`.
  **530 / «origin has been unregistered from Argo Tunnel»** — коннектор не
  работает (контейнер остановлен, упал или вы открываете **старый**
  `*.trycloudflare.com` после пересоздания контейнера). Проверьте
  `docker compose ps cloudflared-quick`, при необходимости
  `docker compose --profile expose up -d cloudflared-quick` и возьмите **новый**
  URL из `docker compose logs cloudflared-quick`.

## Скиллы

Vetted-скиллы (готовые к использованию) лежат в [skills/vetted/](skills/vetted):

- [`browse`](skills/vetted/browse.md) — реальный (не headless) Chromium.
- [`recall`](skills/vetted/recall.md) — поиск по памяти + добавление заметок.
- [`code`](skills/vetted/code.md) — генерация Python через OpenCode.
- [`report`](skills/vetted/report.md) — динамические отчёты md/html/pdf/csv.
- [`export`](skills/vetted/export.md) — выгрузка таблиц/документов.
- [`plot`](skills/vetted/plot.md) — графики.
- [`memory-vs-script`](skills/vetted/memory-vs-script.md) — политика «когда
  память, когда скрипт».
- [`skill-management`](skills/vetted/skill-management.md) — как добавлять свои
  новые скиллы.

Полная политика безопасности — [skills/vetted/POLICY.md](skills/vetted/POLICY.md).

Поток для нового custom-скилла: агент кладёт `.md` в
`skills/custom/<user>/_pending/`, сервис `skill-gate` каждые 10 секунд:
- валидирует ([scripts/validate-skill.py](scripts/validate-skill.py)),
- если ОК — переносит в `_vetted/` (становится доступен сразу),
- если нет — переносит в `_rejected/<UTC>/` вместе с `<name>.audit.json`.

## Память исследований

- Каждый пользователь имеет свою FTS5-БД `workspace/users/<u>/memory.db`.
- Общий read-only индекс `workspace/shared/index.db` агрегирует только то, что
  пользователи положили в `research/`.
- Сервис `memory-indexer` обновляет оба индекса каждые 15 минут.
- Поиск/запись — через [scripts/recall.py](scripts/recall.py); фильтр по `owner`
  обеспечивает, что чужие приватные данные не возвращаются.

## Отчёты, экспорт, графики

- [scripts/build-report.py](scripts/build-report.py) — Jinja2-шаблоны из
  [templates/reports/](templates/reports), форматы md/html/pdf/csv.
- [scripts/export.py](scripts/export.py) — конвертация md/json в pdf/csv/xlsx.
- [scripts/plot.py](scripts/plot.py) — графики через matplotlib (PNG/SVG).
- Все экспорты пишутся в `workspace/users/<user>/exports/`. Кнопка
  «Скачать последний отчёт» в UI смотрит на `latest.<ext>`.

## Само-кодинг через OpenCode

OpenClaw не пишет код в собственном рантайме — он зовёт OpenCode-сервис
([scripts/opencode_run.py](scripts/opencode_run.py)). Параметр `cwd` строго
ограничен `/workspace/users/<user>/scripts/`, что обеспечивает изоляцию. Каждый
сгенерированный файл попадает в `workspace/users/<user>/scripts/registry.json`.

## Структура

```text
openclaw-workspace/
├── docker-compose.yml                     # core services
├── docker-compose.override.yml            # AUTOGENERATED (one openclaw-<user> per user)
├── .env / .env.example
├── config/
│   ├── nginx/{nginx.conf,upstreams.conf,user-map.conf,htpasswd,certs/,ui-fixes.js}
│   ├── opencode/opencode.json
│   ├── openclaw/{openclaw.json,config.yaml}
│   ├── squid/{squid.open.conf,squid.whitelist.conf,active.conf,whitelist.txt}
│   └── users/{users.yaml,users.local.yaml*,users.local.example.yaml}
├── docker/{opencode/,tools/}
├── scripts/
│   ├── users.py             # users registry + sync
│   ├── squid_mode.py        # switch squid policy
│   ├── browse.py            # non-headless Chromium driver
│   ├── recall.py            # memory search/add
│   ├── index_research.py    # FTS indexer
│   ├── build-report.py      # dynamic reports
│   ├── export.py            # csv/xlsx/pdf export
│   ├── plot.py              # matplotlib plots
│   ├── opencode_run.py      # opencode HTTP client
│   ├── validate-skill.py    # skill safety static analyser
│   ├── promote-skill.py     # skill-gate watcher
│   ├── parse-openclaw.py    # session log summarizer
│   ├── generate-whitelist.py
│   └── setup-local.ps1
├── skills/
│   ├── vetted/              # known-safe (read-only)
│   ├── custom/<user>/{_pending,_vetted,_rejected}
│   └── audit-log.md
├── templates/reports/
├── workspace/
│   ├── users/<user>/{research,cache,scripts,exports,memory.db}
│   └── shared/index.db
├── state/
│   ├── <user>/agents/
│   └── users/.salt
├── logs/{squid,skills-audit/}
└── README.md
```

## Безопасность и оговорки

- Любые ключи / пароли, ранее закоммиченные в `.env`, считаются
  скомпрометированными — перевыпустите.
- Генерация пароля для `seed-test` детерминирована (HMAC от `state/users/.salt`).
  Это удобно для разработки, **не** для продакшена. На проде используйте
  `password_source: env:USER_<ID>_PASSWORD` (значение задаётся в среде/CI/Vault).
- «Не-headless браузер» в Docker — это Xvfb-Chromium, наблюдаемый через noVNC.
  Это стандартная индустриальная трактовка «non-headless» для серверного
  окружения; даёт настоящий рендер JS / GPU, который видит сайт.
- Squid в режиме `open` пропускает любые публичные домены; приватные подсети
  (RFC1918, link-local, loopback) заблокированы.
- При `gateway.auth.mode: trusted-proxy` браузерный инструмент ходит на
  `ws://127.0.0.1:18789` без заголовков `X-Forwarded-*`. Задайте в `.env`
  **`OPENCLAW_GATEWAY_PASSWORD`** (тот же пароль видит локальный клиент и шлюз;
  см. [.env.example](.env.example)). Без этого возможна ошибка `1008 unauthorized`.
- Каждый пользовательский OpenClaw запускается в своём контейнере с
  смонтированными ТОЛЬКО его данными. Доступ к `state/<other>/`,
  `workspace/users/<other>/`, `skills/custom/<other>/` физически отсутствует.
