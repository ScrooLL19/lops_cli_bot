# LOPS — правила для агента

## Что это за проект
Один Python-процесс (`main.py`): aiogram polling + FastAPI/uvicorn + APScheduler.
Mini App — статический Vanilla JS/HTML/CSS без сборщика. Хранилище — SQLite
(`aiosqlite`, WAL), схема и миграции живут в `core/database.py`.

## Рабочие команды
Из корня репозитория, в PowerShell:

```powershell
# установка / запуск
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env   # заполнить BOT_TOKEN и ALLOWED_USERS
.venv\Scripts\python main.py   # веб на http://localhost:8080

# проверки перед пушем (CI-последовательность)
ruff check --select E9,F63,F7,F82 .
.venv\Scripts\python -m pytest -q

# один тест / один файл
.venv\Scripts\python -m pytest tests\test_tasks.py -q
.venv\Scripts\python -m pytest tests\test_tasks.py::test_name -q
```

`pytest.ini`: `testpaths = tests`, `pythonpath = .`, `asyncio_mode = auto`
(отдельные `@pytest.mark.asyncio` не нужны). CI ставит Python 3.12,
`requirements.txt` и `ruff`, затем запускает `ruff` и `pytest -q`.

## Карта модулей
- `main.py` — связывает бота, FastAPI, планировщик, cloudflared-туннель и кнопку меню.
- `core/` — инфраструктура: `config.py` (`.env`, `BASE_DIR`), `database.py`
  (схема, миграции, синглтон `get_db()`), `security.py` (валидация initData),
  `access.py` (whitelist из БД), `scheduler.py`, `tunnel.py`, `timeutil.py`.
- `modules/` — доменная логика: `finance.py`, `habits.py`, `nutrition.py`,
  `media_stub.py` (GigaChat Vision: чеки и еда).
- `bot/` — Telegram-слой: `handlers.py`, `keyboards.py`, `notifications.py`.
- `api/` — REST-слой: `deps.py`, `schemas.py`, `routes_*.py`.
- `webapp/` — Mini App: `index.html`, `app.js`, `style.css`, локальный
  `telegram-web-app.js`.
- `deploy/` — установка и обновление на Orange Pi; `scripts/` — утилиты бэкапа и экспорта.

Держите бизнес-логику в `modules/`, а `bot/` и `api/` — тонкими транспортными
слоями. Новые внешние библиотеки добавлять только после согласования.

## HTTP и доступ
- REST-эндпоинты — под `/api`; исключение: публичный `/health` и `/` (статика
  `webapp/` смонтирована на `/static`).
- Mini App шлёт Telegram `initData` в заголовке `X-Telegram-Init-Data`;
  `api/deps.py` проверяет подпись через `core/security.py`, `get_admin_user`
  ограничивает админ-маршруты.
- Пользовательский whitelist хранится в таблице `allowed_users` и засевается из
  `ALLOWED_USERS` только при пустой таблице. Пустой whitelist открывает доступ всем,
  а `DEV_MODE=true` отключает проверку доступа — только для локальной разработки.

## Деньги, время, уведомления
- Денежные суммы в БД и API — целые копейки (`transactions.amount`,
  `ParsedTransaction.amount_cents`, `format_money`); фронт делит на 100.
- В БД время хранится в UTC ISO; локальные даты/время считать через
  `core/timeutil.py` и пользовательскую `users.timezone`.
- Планировщик работает минутным `tick` (`core/scheduler.py`) в UTC-цикле;
  идемпотентность рассылок обеспечивается `notification_log`
  (`Database.was_notified()` / `mark_notified()`), а не только текстом сообщения.

## Схема БД
- Фактический источник схемы — `SCHEMA_SQL` в `core/database.py`;
  `migrations/0001_init.sql` справочный и не выполняется приложением.
- Для изменения схемы: обновить `SCHEMA_SQL`, добавить идемпотентную функцию
  миграции, зарегистрировать её в словаре внутри `_run_migrations()` и поднять
  `CURRENT_SCHEMA_VERSION`. Существующие поля проверять через `PRAGMA table_info`
  перед `ALTER TABLE`.
- Тесты с БД подменяют `core.database._db` временной SQLite-базой в фикстуре `db`;
  для новых интеграционных тестов повторяйте этот шаблон.

## Фронтенд
- При правке `webapp/app.js` или `webapp/style.css` обязательно обновите
  `?v=N` в `webapp/index.html` — в двух местах (`style.css` и `app.js`).
  Без этого Telegram/браузер продолжат показывать старый кэш.
- Telegram WebApp SDK подключается из локального файла `webapp/telegram-web-app.js`,
  не из CDN.

## Релиз и деплой
- `VERSION` читается `/health` и `/api/system/version`, а также показывается при
  старте бота. Поднимайте патч для багфиксов/мелкого UX и минор для новых
  возможностей.
- После пуша в `main` сервер обновляется `deploy/update.sh`: бэкап БД,
  `git pull --ff-only`, установка зависимостей, `systemctl restart lops` и откат
  при неудаче. Не деплойте раньше пуша и не копируйте файлы поверх git-клона.
- `plans/`, `BACKLOG.md`, `BUGS.md` и `.roo/` находятся в `.gitignore` — это
  локальные рабочие заметки/инструкции, их не нужно коммитить.

## Среда на плате (деплой-таргет, с 2026-12-30)
- Сервис `lops.service` работает под пользователем **`tgbot`** (uid 987) через
  drop-in `tgbot-user.conf`; всё дерево `/opt/lops_cli_bot` принадлежит `tgbot`.
- Telegram-трафик бота идёт в **VPN роутера** через сервис `tgbot-route`
  (mark `0x200` → таблица 200 → wlan0 `.116`; релей BLANKVPN **TG-only**).
  Cloudflare и DNS — исключения, идут напрямую (поэтому cloudflared живёт без
  VPN). Без метки/VPN хосты Telegram с платы недоступны — ручные проверки TG
  только через `runuser -u tgbot -- curl ...`.
- Mini App на **постоянном адресе `https://lops.barab.ru`** (с 20:44 30.12,
  v0.25.4): именованный CF-туннель `lops` (id 8400af70), ingress
  `http://localhost:8080` в `/etc/cloudflared/config.yml` (protocol http2),
  токен в `.env` ключом **`CLOUDFLARED_TUNNEL_TOKEN`** (с D! — частая ошибка) и
  `WEBAPP_URL=https://lops.barab.ru`. Второй туннель `3dprint`
  (`3dprint.barab.ru`, id 32e4db55) создан, настраивается отдельно (токен —
  `Orange Pi/backups/3dprint-tunnel-token.txt`). Quick Tunnel **удалён из кода**
  (v0.26.0): туннель запускается только при заданном `CLOUDFLARED_TUNNEL_TOKEN`
  (класс `CloudflaredTunnel` в `core/tunnel.py`), пустой токен = туннель не
  запускается. ts.net-ссылки вне tailnet не работают.
- Watchdog/готовность туннеля — по **внутренним** признакам
  (`tunnel_healthy_locally`: ESTAB cloudflared к эджу :7844 + локальный
  /health): ТСПУ провайдера резалит публичные пробы с самой платы, они дают
  ложные смерти. Кнопка меню ставится сразу при старте по `WEBAPP_URL`
  (DNS-ожидания больше нет — домен постоянный).
- Полный список нюансов (egress-ловушка `api.ipify.org`, статический DNS,
  `safe.directory`, синхронизация грязного дерева) — `deploy/README.md` §8.
  Контекст сети платы — репозиторий «Orange Pi», `docs/issues.md` №9–12.

## Не трогать
Не читать, изменять и не выводить содержимое `.env`, токенов, ключей, локальной БД
(`data/`, `*.db`, `*.db-wal`, `*.db-shm`) и других секретов. Для проверки состава
настроек используйте `.env.example` и `core/config.py`.
