# LOPS — Архитектура, структура проекта, деплой и автообновление

## 1. Финальная структура проекта

```text
lops_cli_bot/
├── .env.example             # Шаблон конфигурации
├── .gitignore               # venv/, .env, data/, *.db*, __pycache__/
├── requirements.txt         # Зависимости
├── main.py                  # Точка входа: FastAPI + aiogram + APScheduler
├── README.md                # Документация
├── BACKLOG.md               # Бэклог
├── VERSION                  # Текущая версия (для автообновления)
│
├── core/                    # Инфраструктурный слой
│   ├── __init__.py
│   ├── config.py            # Pydantic Settings (.env)
│   ├── database.py          # SQLite WAL, миграции, seed
│   ├── security.py          # initData HMAC, whitelist
│   ├── scheduler.py         # APScheduler: tick-задачи
│   └── logging.py           # Единая настройка логов
│
├── modules/                 # Доменная логика (без aiogram/FastAPI)
│   ├── __init__.py
│   ├── finance.py
│   ├── habits.py
│   └── media_stub.py        # Абстракция ReceiptRecognizer (GigaChat Vision)
│
├── bot/                     # Telegram-слой (aiogram 3)
│   ├── __init__.py
│   ├── handlers.py
│   ├── keyboards.py         # Inline-клавиатуры
│   └── notifications.py
│
├── api/                     # Веб-слой (FastAPI)
│   ├── __init__.py
│   ├── deps.py              # Зависимости (auth, db)
│   ├── schemas.py           # Pydantic-модели запросов/ответов
│   ├── routes_finance.py
│   ├── routes_habits.py
│   ├── routes_settings.py
│   └── routes_system.py     # /health, /version, /update (check/apply)
│
├── webapp/                  # Статика Mini App
│   ├── index.html
│   ├── style.css
│   └── app.js
│
├── migrations/              # SQL-миграции
│   └── 0001_init.sql
│
├── scripts/                 # Утилиты
│   ├── backup_db.py
│   └── export_xlsx.py
│
├── deploy/                  # Деплой на Orange Pi
│   ├── lops.service
│   ├── update.sh            # Бэкап → git pull → pip → миграции → restart
│   ├── cloudflared-config.yml
│   └── README.md
│
├── tests/                   # pytest
│   ├── __init__.py
│   ├── test_finance.py
│   ├── test_habits.py
│   └── test_security.py
│
└── data/                    # БД (в .gitignore)
    └── lops.db
```

## 2. Принципы организации

- **`core/`** — инфраструктура, не знает о домене.
- **`modules/`** — чистая бизнес-логика; **не** импортирует `aiogram`/`fastapi`, поэтому переиспользуется ботом, API и планировщиком.
- **`bot/`** и **`api/`** — тонкие транспортные слои поверх `modules/`.
- **`webapp/`** — только статика; Python-код API вынесен в `api/`.
- Новые модули (КБЖУ, сканер чеков) подключаются как плагины в `modules/` + роутер в `api/`.

## 3. Схема слоёв

```mermaid
flowchart TD
  subgraph Transport
    BOT[bot: aiogram]
    API[api: FastAPI]
    STATIC[webapp: static]
  end
  subgraph Domain
    FIN[modules.finance]
    HAB[modules.habits]
    MED[modules.media_stub]
  end
  subgraph Core
    CFG[core.config]
    DB[core.database]
    SEC[core.security]
    SCH[core.scheduler]
  end
  BOT --> FIN
  BOT --> HAB
  API --> FIN
  API --> HAB
  API --> MED
  SCH --> FIN
  SCH --> HAB
  FIN --> DB
  HAB --> DB
  MED --> CFG
  BOT --> SEC
  API --> SEC
  STATIC --> API
```

## 4. Деплой на Orange Pi 3 LTS

- Приложение в `/opt/lops_cli_bot` (git-клон репозитория), venv в `/opt/lops_cli_bot/venv`.
- `.env` с реальными значениями (не в git).
- `systemd`: юнит `lops.service` (Restart=always, EnvironmentFile=.env).
- HTTPS через `cloudflared` (именованный туннель → `http://localhost:8080`).
- Порт веб-сервера: **8080**. TZ по умолчанию: `Asia/Krasnoyarsk`.
- БД в `data/lops.db`, WAL; ночной бэкап в Telegram.
- Устройство: `192.168.0.151`.

## 5. Автообновление по кнопке (pull on demand) — выбранный подход

Источник версий — GitHub `https://github.com/ScrooLL19/LOPS` (ветка `main`). Обновление инициирует пользователь из Mini App.

### Эндпоинты (`api/routes_system.py`)
| Метод | Путь | Назначение |
|-------|------|-----------|
| GET | `/api/system/version` | Текущая версия (`VERSION` + git-хэш) |
| POST | `/api/system/update/check` | `git fetch` (read-only) → сравнение → `{current, latest, has_update, notes}` |
| POST | `/api/system/update/apply` | Detached-запуск `deploy/update.sh` → ответ «запущено» |

### `deploy/update.sh`
1. Бэкап БД (`scripts/backup_db.py`).
2. `git pull --ff-only`.
3. `venv/bin/pip install -r requirements.txt`.
4. Прогон миграций (`core/database.py`).
5. `systemctl restart lops`.
6. При ошибке — `git checkout <previous>` + рестарт (rollback).

### Детач от процесса
- Запуск через `systemd-run --unit=lops-update-<ts> deploy/update.sh` (или `setsid nohup`), чтобы обновление пережило рестарт сервиса.

### Безопасность
- Только админ (`ADMIN_USER_ID`); проверка платформы (Linux) и флаг `SELF_UPDATE_ENABLED`.
- `git pull --ff-only` — без merge-конфликтов; никаких пользовательских аргументов в командах.
- Для приватного репозитория — доступ по токену (PAT) в `.env` / credential helper.

### UX кнопки (вкладка «Настройки»)
- Блок «О приложении»: текущая версия, кнопка «Проверить обновление».
- При наличии новой версии — кнопка «Обновить и перезапустить», индикатор прогресса.
- После рестарта — авто-переподключение/перезагрузка Mini App.

### Альтернативы (в backlog)
- systemd timer (периодический pull) и GitHub webhook/Actions — см. `BACKLOG.md`.

## 6. Надёжность

- Обязательный **бэкап БД** перед обновлением.
- Rollback по git-тегу + восстановление БД из бэкапа.
- Обновление только после успешной установки зависимостей и миграций.

## 7. Рабочий процесс разработки и деплоя (git)

Рекомендуемый процесс (важно для кнопки обновления):

1. **Разработка на Windows** (`C:\Users\barab\Desktop\lops_cli_bot`):
   - `git init` (один раз) → `git remote add origin https://github.com/ScrooLL19/LOPS.git`.
   - Коммит и `git push origin main`.
   - Альтернатива: загрузка файлов через GitHub Web UI (тоже создаёт коммиты).
2. **Первичная установка на Orange Pi** (`192.168.0.151`):
   - `git clone https://github.com/ScrooLL19/LOPS.git /opt/lops_cli_bot`.
   - Создать `venv`, установить зависимости, положить `.env`.
   - Включить `systemd`-юнит.
3. **Обновление**: `git push` (или Web UI) → в Mini App кнопка «Проверить обновление» → `git pull` на сервере → рестарт.

Правила:
- **Не смешивать** `git` и `scp` для кода: копирование файлов поверх клона ломает `git pull`. `scp` — только для `.env`, бэкапов и первичной заливки.
- Для приватного репозитория — использовать PAT/токен для `git pull` на сервере.
