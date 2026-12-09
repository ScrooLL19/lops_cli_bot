# LOPS — План разработки (приоритезированный)

Приоритеты: **P0** — фундамент (без этого ничего не запускается) → **P5** — качество.
Принцип: как можно раньше получить запускаемый скелет, затем наращивать функциональность.

## P0 — Фундамент (критично)
1. Структура папок + `requirements.txt`, `.env.example`, `.gitignore`, `VERSION`.
2. `core/config.py` — Pydantic Settings (.env, ALLOWED_USERS, TZ, порт, ADMIN_USER_ID, SELF_UPDATE, GigaChat-плейсхолдеры).
3. `core/logging.py` — единая настройка логов.
4. `core/database.py` — SQLite WAL, `busy_timeout`, миграции (`schema_version`), все таблицы + `quick_templates` + `routines`/`routine_items` + `notification_log`, индексы, seed категорий.
5. `core/security.py` — валидация initData HMAC-SHA256, auth_date, whitelist, FastAPI dependency.

**Результат P0:** подключение к БД, схема, конфиг и защита готовы.

## P1 — Домен (ядро ценности)
6. `modules/finance.py` — парсер, CRUD, категории, лимиты, дневной бюджет, регулярные платежи/доходы, прогноз, тренд, Excel.
7. `modules/habits.py` — boolean/counter/avoid, расписания, streak, freeze, `min_value`, heatmap, рутины, логи.
8. `modules/media_stub.py` — абстракция `ReceiptRecognizer` (GigaChat Vision) + заглушка.

**Результат P1:** вся бизнес-логика доступна и тестируема без Telegram/веба.

## P2 — Транспорт и запуск (первый рабочий бот)
9. `bot/keyboards.py` — inline-клавиатуры.
10. `bot/handlers.py` — /start, парсинг сообщений, кнопки отмены/отметок, фото-чеки.
11. `bot/notifications.py` — брифинг, чек-ин, алерты лимитов, недельный отчёт.
12. `core/scheduler.py` — минутный tick (брифинги, напоминания, алерты, бэкап).
13. `api/` — deps, schemas, routes_finance/habits/settings/system.
14. `main.py` — оркестрация uvicorn + aiogram + APScheduler, раздача статики.

**Результат P2:** бот работает в чате; REST API отвечает; можно запустить на Orange Pi.

## P3 — Mini App (фронтенд)
15. `webapp/index.html` — 4 вкладки.
16. `webapp/style.css` — тёмная CLI/Linear-тема, адаптив.
17. `webapp/app.js` — API с initData, SVG-графики, прогресс-бары, календарь, heatmap, UX-фишки, блок обновления.

**Результат P3:** полноценный визуальный дашборд.

## P4 — Деплой и обновление
18. `migrations/0001_init.sql` — SQL-схема.
19. `scripts/backup_db.py`, `scripts/export_xlsx.py`.
20. `deploy/lops.service`, `deploy/update.sh`, `deploy/cloudflared-config.yml`, `deploy/README.md`.
21. `README.md` — установка, запуск, деплой на Orange Pi, cloudflared, systemd, обновление по кнопке.
22. Настройка git: локальный `git init` + remote + push; `git clone` на Orange Pi.

**Результат P4:** автозапуск через systemd, HTTPS через cloudflared, обновление по кнопке.

## P5 — Качество
23. `tests/` — pytest: парсер финансов, расчёт streak, валидация initData.
24. Smoke-test (бот + API + веб) на Orange Pi.
25. Финализация `README.md` и `BACKLOG.md`.

## Критический путь (минимальный запускаемый продукт)
`P0 → P1 → P2` — уже даёт работающего бота. Далее `P3` (UI) и `P4` (деплой).

## Технические параметры (утверждено)
- Репозиторий: `https://github.com/ScrooLL19/LOPS` (ветка `main`).
- Порт веб-сервера: `8080`.
- Времена брифинга по умолчанию: утро `10:00`, вечер `23:00` (TZ `Asia/Krasnoyarsk`).
- Seed-категории: Еда, Транспорт, Дом, Покупки, Здоровье, Развлечения, Подписки, Прочее + Зарплата, Прочий доход.
- GigaChat: аккаунта нет — заглушка + плейсхолдеры в `.env`.
- Деплой: перенос на Orange Pi (`192.168.0.151`) через `scp`/`git clone`; автозапуск systemd.
