# LOPS — Life Ops

Личный ассистент «пульт управления рутиной» в формате Telegram-бота со встроенным **Telegram Mini App**: финансы (учёт, лимиты, регулярные платежи, аналитика), трекер привычек (серии, заморозка, heatmap), утренние брифинги и вечерние чек-ины, экспорт в Excel.

## Возможности

**Бот (чат):**
- Быстрый ввод операций: `350 кофе`, `+50000 аванс`, `1500.50 такси`.
- Автоопределение категории по ключевым словам, отмена записи по inline-кнопке.
- Утренний брифинг (10:00) и вечерний чек-ин (23:00) с кнопками отметки привычек.
- Напоминания о привычках и регулярных платежах, алерты по лимитам (80% / 100%).
- Экспорт отчёта за месяц в `.xlsx` командой `/report`.
- Распознавание чеков через GigaChat Vision (фундамент; выключается флагом).

**Mini App (тёмная CLI/Linear-тема):**
- 4 вкладки: Сегодня, Финансы, Привычки, Настройки.
- Умный дневной лимит, прогресс-бары, кольцевая диаграмма, тренд 6 мес., прогноз burn rate.
- Календарь дисциплины и heatmap, серии (streak).
- Обновление приложения по кнопке.

## Технологии

Python 3.11+ (целевой 3.13) · aiogram 3 · FastAPI + uvicorn · APScheduler · SQLite (aiosqlite, WAL) · openpyxl · pydantic-settings · Vanilla JS + SVG.

## Структура

```text
core/      — конфиг, БД, безопасность, планировщик, логи, время
modules/   — доменная логика: finance, habits, media_stub
bot/       — aiogram: handlers, keyboards, notifications
api/       — FastAPI: deps, schemas, routes_*
webapp/    — Mini App: index.html, style.css, app.js
migrations/· scripts/ · deploy/ · tests/
```

## Быстрый старт (разработка)

```bash
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
copy .env.example .env       # заполните BOT_TOKEN и ALLOWED_USERS
python main.py
```

Web-сервер поднимется на `http://localhost:8080`.

## Переменные окружения

| Переменная | Назначение |
|-----------|-----------|
| `BOT_TOKEN` | Токен бота (@BotFather) |
| `ALLOWED_USERS` | Белый список ID/@username через запятую |
| `ADMIN_USER_ID` | ID админа (кнопка обновления); пусто = первый из списка |
| `WEBAPP_URL` | Публичный HTTPS-адрес Mini App (не нужен при `QUICK_TUNNEL_ENABLED`) |
| `WEB_HOST` / `WEB_PORT` | Адрес и порт веб-сервера (по умолчанию 0.0.0.0:8080) |
| `QUICK_TUNNEL_ENABLED` | Публичный HTTPS без аккаунта Cloudflare (`trycloudflare.com`), URL меняется при рестарте |
| `QUICK_TUNNEL_PROTOCOL` | Протокол cloudflared-туннеля (по умолчанию `http2`) |
| `CLOUDFLARED_PATH` | Путь к бинарю cloudflared (пусто — скачается автоматически) |
| `TIMEZONE` | Часовой пояс (по умолчанию Asia/Krasnoyarsk) |
| `DATABASE_PATH` | Путь к БД (по умолчанию data/lops.db) |
| `MORNING_TIME` / `EVENING_TIME` | Времена брифинга/чек-ина (по умолчанию 10:00 / 23:00) |
| `SELF_UPDATE_ENABLED` | Включить обновление по кнопке |
| `GIT_REPO_URL` / `GIT_BRANCH` / `APP_DIR` | Параметры обновления |
| `VISION_ENABLED`, `GIGACHAT_*` | Распознавание чеков (GigaChat Vision) |
| `DEV_MODE` | Отключить строгую проверку доступа (только локально) |

## Деплой на Orange Pi — одной командой

Репозиторий публичный, поэтому установка сводится к одной строке (нужен `curl`):

```bash
curl -fsSL https://raw.githubusercontent.com/ScrooLL19/lops_cli_bot/main/deploy/install.sh | sudo bash
```

Скрипт [`deploy/install.sh`](deploy/install.sh:1) сам: ставит пакеты, клонирует/обновляет репозиторий в `/opt/lops_cli_bot`, создаёт venv и ставит зависимости, создаёт `.env`, устанавливает и запускает systemd-сервис `lops` с автозапуском.

С заполнением `.env` и постоянным HTTPS-туннелем Cloudflare (нужен домен в Cloudflare):

```bash
sudo BOT_TOKEN=123456:ABC... ALLOWED_USERS=210754903 ADMIN_USER_ID=210754903 \
     DOMAIN=lops.example.com bash /opt/lops_cli_bot/deploy/install.sh
```

Подробная инструкция (ручные шаги, варианты туннеля, обновление, бэкапы) — в [`deploy/README.md`](deploy/README.md:1).

## Обновление по кнопке

1. Выложите новую версию на GitHub (push или Web UI).
2. В Mini App → «Настройки» → «Проверить обновление» → «Обновить и перезапустить».
3. `deploy/update.sh` делает бэкап БД, `git pull`, установку зависимостей и рестарт сервиса.

> Сервер должен быть **git-клоном** репозитория. Не копируйте код через `scp` поверх клона — это ломает `git pull`.

## Тесты

```bash
pytest
```

## Документация

- [`plans/design-modules.md`](plans/design-modules.md) — детальный дизайн модулей и API.
- [`plans/architecture.md`](plans/architecture.md) — структура, деплой, обновление.
- [`plans/dev-plan.md`](plans/dev-plan.md) — приоритезированный план разработки.
- [`BACKLOG.md`](BACKLOG.md) — принятое, отклонённое и отложенное.
