"""Подключение к SQLite (WAL), инициализация схемы, миграции и seed категорий."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

import aiosqlite

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)

CURRENT_SCHEMA_VERSION = 9


def utcnow_iso() -> str:
    """Текущее время в UTC в ISO-формате (для хранения в БД)."""
    return datetime.now(timezone.utc).isoformat()


# --------------------------- Схема БД ---------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    user_id        INTEGER PRIMARY KEY,
    username       TEXT,
    monthly_budget INTEGER NOT NULL DEFAULT 0,
    timezone       TEXT NOT NULL DEFAULT 'UTC',
    morning_time   TEXT NOT NULL DEFAULT '10:00',
    evening_time   TEXT NOT NULL DEFAULT '23:00',
    finance_enabled INTEGER NOT NULL DEFAULT 1,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS categories (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    name          TEXT NOT NULL,
    icon          TEXT NOT NULL DEFAULT '',
    type          TEXT NOT NULL DEFAULT 'expense',
    monthly_limit INTEGER,
    keywords      TEXT NOT NULL DEFAULT '',
    is_archived   INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS transactions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    category_id  INTEGER,
    type         TEXT NOT NULL,
    amount       INTEGER NOT NULL,
    comment      TEXT NOT NULL DEFAULT '',
    receipt_data TEXT,
    is_deleted   INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (category_id) REFERENCES categories(id)
);

CREATE TABLE IF NOT EXISTS recurring_payments (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL,
    title             TEXT NOT NULL,
    amount            INTEGER NOT NULL,
    category_id       INTEGER,
    day_of_month      INTEGER NOT NULL DEFAULT 1,
    remind_days_before INTEGER NOT NULL DEFAULT 2,
    last_paid_month   TEXT,
    is_active         INTEGER NOT NULL DEFAULT 1,
    type              TEXT NOT NULL DEFAULT 'expense',
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS habits (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    title          TEXT NOT NULL,
    icon           TEXT NOT NULL DEFAULT '',
    kind           TEXT NOT NULL DEFAULT 'habit',
    habit_type     TEXT NOT NULL DEFAULT 'boolean',
    target_value   INTEGER NOT NULL DEFAULT 1,
    step_value     INTEGER NOT NULL DEFAULT 1,
    min_value      INTEGER NOT NULL DEFAULT 0,
    unit           TEXT NOT NULL DEFAULT '',
    schedule_type  TEXT NOT NULL DEFAULT 'daily',
    schedule_value TEXT NOT NULL DEFAULT '[]',
    remind_times   TEXT NOT NULL DEFAULT '[]',
    part_of_day    TEXT NOT NULL DEFAULT 'anytime',
    is_archived    INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL DEFAULT '',
    auto_freeze    INTEGER NOT NULL DEFAULT 0,
    postponed_to   TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS habit_logs (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    habit_id INTEGER NOT NULL,
    user_id  INTEGER NOT NULL,
    log_date TEXT NOT NULL,
    value    INTEGER NOT NULL DEFAULT 0,
    status   TEXT NOT NULL DEFAULT 'done',
    note     TEXT NOT NULL DEFAULT '',
    auto     INTEGER NOT NULL DEFAULT 0,
    UNIQUE (habit_id, log_date),
    FOREIGN KEY (habit_id) REFERENCES habits(id)
);

CREATE TABLE IF NOT EXISTS quick_templates (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    title       TEXT NOT NULL,
    amount      INTEGER NOT NULL,
    category_id INTEGER,
    icon        TEXT NOT NULL DEFAULT '',
    sort        INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS notification_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    key        TEXT NOT NULL,
    period     TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, key, period)
);

-- Питание / КБЖУ
CREATE TABLE IF NOT EXISTS nutrition_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    log_date   TEXT NOT NULL,
    meal       TEXT NOT NULL DEFAULT 'other',
    name       TEXT NOT NULL DEFAULT '',
    weight     REAL NOT NULL DEFAULT 0,
    calories   REAL NOT NULL DEFAULT 0,
    protein    REAL NOT NULL DEFAULT 0,
    fat        REAL NOT NULL DEFAULT 0,
    carbs      REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS nutrition_targets (
    user_id  INTEGER PRIMARY KEY,
    calories REAL NOT NULL DEFAULT 0,
    protein  REAL NOT NULL DEFAULT 0,
    fat      REAL NOT NULL DEFAULT 0,
    carbs    REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

-- Справочник продуктов (КБЖУ на 100 г)
CREATE TABLE IF NOT EXISTS food_products (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    name        TEXT NOT NULL,
    calories    REAL NOT NULL DEFAULT 0,
    protein     REAL NOT NULL DEFAULT 0,
    fat         REAL NOT NULL DEFAULT 0,
    carbs       REAL NOT NULL DEFAULT 0,
    is_archived INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

-- Учёт воды
CREATE TABLE IF NOT EXISTS water_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    log_date   TEXT NOT NULL,
    amount_ml  INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS water_targets (
    user_id   INTEGER PRIMARY KEY,
    amount_ml INTEGER NOT NULL DEFAULT 2000,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

-- Дневник веса
CREATE TABLE IF NOT EXISTS weight_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    log_date   TEXT NOT NULL,
    weight_kg  REAL NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, log_date),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

-- Долги
CREATE TABLE IF NOT EXISTS debts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL,
    counterparty TEXT NOT NULL,
    amount       INTEGER NOT NULL,
    direction    TEXT NOT NULL DEFAULT 'owed_to_me',
    status       TEXT NOT NULL DEFAULT 'open',
    due_date     TEXT,
    note         TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    closed_at    TEXT,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

-- Доступ пользователей (whitelist, управляемый из Mini App)
CREATE TABLE IF NOT EXISTS allowed_users (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER UNIQUE,
    username   TEXT,
    is_active  INTEGER NOT NULL DEFAULT 1,
    added_by   INTEGER,
    created_at TEXT NOT NULL
);

-- Заявки на доступ от незнакомцев (без уведомлений админу)
CREATE TABLE IF NOT EXISTS access_requests (
    user_id    INTEGER PRIMARY KEY,
    username   TEXT,
    first_seen TEXT NOT NULL,
    last_seen  TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending'
);

CREATE INDEX IF NOT EXISTS idx_transactions_user_created ON transactions(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_transactions_user_deleted ON transactions(user_id, is_deleted);
CREATE INDEX IF NOT EXISTS idx_habit_logs_user_date ON habit_logs(user_id, log_date);
CREATE INDEX IF NOT EXISTS idx_categories_user ON categories(user_id, type);
CREATE INDEX IF NOT EXISTS idx_notification_log_lookup ON notification_log(user_id, key, period);
CREATE INDEX IF NOT EXISTS idx_nutrition_user_date ON nutrition_log(user_id, log_date);
CREATE INDEX IF NOT EXISTS idx_food_products_user ON food_products(user_id, is_archived);
CREATE INDEX IF NOT EXISTS idx_water_user_date ON water_log(user_id, log_date);
CREATE INDEX IF NOT EXISTS idx_weight_user_date ON weight_log(user_id, log_date);
CREATE INDEX IF NOT EXISTS idx_debts_user_status ON debts(user_id, status);
"""


# --------------------------- Seed категорий ---------------------------

# (name, icon, type, keywords) — ключевые слова матчатся по вхождению в комментарий;
# при нескольких совпадениях выбирается самое длинное (самое специфичное).
DEFAULT_CATEGORIES: list[tuple[str, str, str, str]] = [
    # --- Расходы ---
    ("Продукты", "🛒", "expense", "продукты,супермаркет,магазин,пятёрочка,пятерочка,магнит,лента,ашан,перекрёсток,дикси"),
    ("Кафе и рестораны", "🍔", "expense", "кафе,ресторан,столовая,обед,ужин,завтрак,ланч,бизнес-ланч"),
    ("Кофе", "☕", "expense", "кофе,кофейня,латте,капучино,эспрессо,американо,раф"),
    ("Фастфуд", "🍕", "expense", "фастфуд,бургер,пицца,шаурма,макдональдс,вкусно и точка,кфс,додо,суши,роллы"),
    ("Такси", "🚕", "expense", "такси,ситимобил,uber,яндекс.такси"),
    ("Транспорт", "🚌", "expense", "метро,автобус,трамвай,троллейбус,электричка,проезд,каршеринг,самокат"),
    ("Авто", "⛽", "expense", "бензин,заправка,азс,лукойл,газпромнефть,мойка,парковка,шиномонтаж,автосервис,автозапчасти"),
    ("Дом и ремонт", "🏠", "expense", "дом,квартира,аренда,съём,съем,ремонт,мебель,стройматериалы,хозтовары"),
    ("ЖКХ", "💡", "expense", "жкх,коммуналка,коммунальные,электричество,отопление,водоснабжение,квартплата"),
    ("Связь и интернет", "📱", "expense", "связь,мобильная,телефон,интернет,мтс,билайн,мегафон,теле2,wifi,роутер"),
    ("Подписки", "📺", "expense", "подписка,подписки,нетфликс,spotify,яндекс плюс,кион,okko,софт,антивирус"),
    ("Покупки", "🛍", "expense", "покупки,одежда,обувь,аксессуары,маркетплейс,озон,вайлдберриз,авито,техника,электроника"),
    ("Аптека", "💊", "expense", "аптека,лекарства,таблетки,витамины,препараты"),
    ("Здоровье", "🏥", "expense", "врач,клиника,больница,стоматолог,анализы,приём,прием,медицина,медосмотр"),
    ("Красота", "💄", "expense", "красота,парикмахер,барбер,косметика,маникюр,салон,уход,массаж"),
    ("Спорт", "🏋️", "expense", "спорт,фитнес,зал,тренажёрный,бассейн,йога,спортзал,абонемент"),
    ("Развлечения", "🎬", "expense", "кино,театр,концерт,музей,развлечения,боулинг,аттракцион"),
    ("Игры", "🎮", "expense", "игры,steam,playstation,xbox,донат,игровой"),
    ("Бары и алкоголь", "🍺", "expense", "бар,алкоголь,пиво,вино,коктейль,паб,виски"),
    ("Путешествия", "✈️", "expense", "путешествие,поездка,отпуск,авиабилет,билеты,поезд,отель,гостиница,туризм,виза"),
    ("Образование", "📚", "expense", "образование,курс,курсы,обучение,книги,книга,учебник,тренинг,вебинар,репетитор"),
    ("Подарки", "🎁", "expense", "подарок,подарки,презент,цветы,букет"),
    ("Питомцы", "🐾", "expense", "питомец,корм,ветеринар,зоомагазин,наполнитель,кот,собака"),
    ("Дети", "👶", "expense", "дети,ребёнок,ребенок,садик,детский,игрушки,школа,подгузники"),
    ("Налоги и сборы", "🧾", "expense", "налог,налоги,госпошлина,штраф,госуслуги,пошлина,сбор"),
    ("Кредиты", "🏦", "expense", "кредит,проценты,рассрочка,займ,платёж по кредиту"),
    ("Страховки", "🛡", "expense", "страховка,страхование,осаго,каско,полис"),
    ("Банк и комиссии", "💳", "expense", "комиссия,комиссии,обслуживание,банк,перевод,снятие"),
    ("Прочее", "📦", "expense", ""),
    # --- Доходы ---
    ("Зарплата", "💰", "income", "зарплата,аванс,премия,зп,оклад,получка"),
    ("Подработка", "💵", "income", "подработка,фриланс,халтура,заказ,гонорар,кэшбэк,кешбэк,возврат"),
    ("Прочий доход", "🎁", "income", ""),
]


# Стартовый справочник продуктов: (name, calories, protein, fat, carbs) на 100 г.
DEFAULT_FOOD_PRODUCTS: list[tuple[str, float, float, float, float]] = [
    ("Овсянка (варёная)", 88, 3.0, 1.7, 15.0),
    ("Гречка (варёная)", 110, 4.0, 1.1, 21.0),
    ("Рис (варёный)", 130, 2.7, 0.3, 28.0),
    ("Куриная грудка", 165, 31.0, 3.6, 0.0),
    ("Говядина", 250, 26.0, 16.0, 0.0),
    ("Яйцо куриное", 155, 13.0, 11.0, 1.1),
    ("Творог 5%", 121, 17.0, 5.0, 3.0),
    ("Молоко 2.5%", 52, 2.8, 2.5, 4.7),
    ("Сыр", 350, 25.0, 27.0, 0.0),
    ("Хлеб", 265, 9.0, 3.2, 49.0),
    ("Банан", 89, 1.1, 0.3, 23.0),
    ("Яблоко", 52, 0.3, 0.2, 14.0),
    ("Картофель", 77, 2.0, 0.1, 17.0),
    ("Борщ", 60, 3.0, 2.0, 6.0),
    ("Пицца", 265, 11.0, 10.0, 33.0),
]


async def _migrate_drop_routines(db: "Database") -> None:
    """v2: концепт рутин удалён — убираем таблицы routines/routine_items."""
    await db.execute("DROP TABLE IF EXISTS routine_items")
    await db.execute("DROP TABLE IF EXISTS routines")


async def _migrate_add_part_of_day(db: "Database") -> None:
    """v3: привычки получают тег времени суток (morning/evening/anytime). Идемпотентно."""
    cols = await db.fetchall("PRAGMA table_info(habits)")
    if any(col["name"] == "part_of_day" for col in cols):
        return
    await db.execute(
        "ALTER TABLE habits ADD COLUMN part_of_day TEXT NOT NULL DEFAULT 'anytime'"
    )


async def _migrate_add_habit_created_at(db: "Database") -> None:
    """v5: у привычек появляется дата создания (якорь для серии негативных). Идемпотентно."""
    cols = await db.fetchall("PRAGMA table_info(habits)")
    if any(col["name"] == "created_at" for col in cols):
        return
    await db.execute("ALTER TABLE habits ADD COLUMN created_at TEXT NOT NULL DEFAULT ''")
    # Существующим привычкам ставим текущий момент (реальная дата создания не хранилась).
    await db.execute("UPDATE habits SET created_at = ? WHERE created_at = ''", (utcnow_iso(),))


async def _migrate_add_habit_kind(db: "Database") -> None:
    """v6: тип записи — привычка / периодическая задача / задача. Идемпотентно."""
    cols = await db.fetchall("PRAGMA table_info(habits)")
    if any(col["name"] == "kind" for col in cols):
        return
    await db.execute("ALTER TABLE habits ADD COLUMN kind TEXT NOT NULL DEFAULT 'habit'")


async def _migrate_add_spare_days(db: "Database") -> None:
    """v7: запасные дни — авто-заморозка серий. Идемпотентно."""
    cols = await db.fetchall("PRAGMA table_info(habits)")
    if not any(col["name"] == "auto_freeze" for col in cols):
        await db.execute("ALTER TABLE habits ADD COLUMN auto_freeze INTEGER NOT NULL DEFAULT 0")
    log_cols = await db.fetchall("PRAGMA table_info(habit_logs)")
    if not any(col["name"] == "auto" for col in log_cols):
        await db.execute("ALTER TABLE habit_logs ADD COLUMN auto INTEGER NOT NULL DEFAULT 0")


async def _migrate_add_postponed_to(db: "Database") -> None:
    """v8: перенос задачи на другой день (кнопка «На завтра» в напоминаниях). Идемпотентно."""
    cols = await db.fetchall("PRAGMA table_info(habits)")
    if any(col["name"] == "postponed_to" for col in cols):
        return
    await db.execute("ALTER TABLE habits ADD COLUMN postponed_to TEXT NOT NULL DEFAULT ''")


async def _migrate_add_finance_enabled(db: "Database") -> None:
    """v9: тумблер финансового раздела у пользователя. Идемпотентно."""
    cols = await db.fetchall("PRAGMA table_info(users)")
    if any(col["name"] == "finance_enabled" for col in cols):
        return
    await db.execute(
        "ALTER TABLE users ADD COLUMN finance_enabled INTEGER NOT NULL DEFAULT 1"
    )


async def _migrate_seed_categories(db: "Database") -> None:
    """v4: дополнить набор категорий у существующих пользователей (по имени+типу).

    Добавляет только отсутствующие категории из DEFAULT_CATEGORIES, не трогая
    пользовательские и не перезаписывая ключевые слова уже существующих.
    """
    users = await db.fetchall("SELECT user_id FROM users")
    for row in users:
        user_id = int(row["user_id"])
        existing = await db.fetchall(
            "SELECT name, type FROM categories WHERE user_id = ?", (user_id,)
        )
        have = {(str(r["name"]), str(r["type"])) for r in existing}
        rows = [
            (user_id, name, icon, ctype, keywords)
            for name, icon, ctype, keywords in DEFAULT_CATEGORIES
            if (name, ctype) not in have
        ]
        if rows:
            await db.executemany(
                "INSERT INTO categories (user_id, name, icon, type, keywords) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )
            logger.info("Миграция v4: пользователю %s добавлено категорий: %s", user_id, len(rows))


class Database:
    """Обёртка над aiosqlite с единым соединением, WAL и busy_timeout."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected. Call connect() first.")
        return self._conn

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA busy_timeout=5000;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")
        await self._conn.commit()
        logger.info("SQLite подключён: %s", self.path)

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # --------------------------- Низкоуровневые операции ---------------------------

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        async with self._lock:
            await self.conn.execute(sql, params)
            await self.conn.commit()

    async def execute_returning_id(self, sql: str, params: Sequence[Any] = ()) -> int:
        async with self._lock:
            cursor = await self.conn.execute(sql, params)
            await self.conn.commit()
            return int(cursor.lastrowid or 0)

    async def executemany(self, sql: str, seq: Iterable[Sequence[Any]]) -> None:
        async with self._lock:
            await self.conn.executemany(sql, seq)
            await self.conn.commit()

    async def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[aiosqlite.Row]:
        async with self._lock:
            cursor = await self.conn.execute(sql, params)
            rows = await cursor.fetchall()
            await cursor.close()
            return list(rows)

    async def fetchone(self, sql: str, params: Sequence[Any] = ()) -> aiosqlite.Row | None:
        async with self._lock:
            cursor = await self.conn.execute(sql, params)
            row = await cursor.fetchone()
            await cursor.close()
            return row

    # --------------------------- Инициализация и миграции ---------------------------

    async def init(self) -> None:
        """Создать схему, применить миграции и установить версию."""
        async with self._lock:
            await self.conn.executescript(SCHEMA_SQL)
            await self.conn.commit()
        await self._run_migrations()

    async def _current_version(self) -> int:
        row = await self.fetchone("SELECT version FROM schema_version LIMIT 1")
        return int(row["version"]) if row else 0

    async def _set_version(self, version: int) -> None:
        await self.execute("DELETE FROM schema_version")
        await self.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))

    async def _run_migrations(self) -> None:
        version = await self._current_version()
        if version >= CURRENT_SCHEMA_VERSION:
            return
        # Миграции применяются по возрастанию. Для v1 схема уже создана SCHEMA_SQL.
        migrations = {
            2: _migrate_drop_routines,
            3: _migrate_add_part_of_day,
            4: _migrate_seed_categories,
            5: _migrate_add_habit_created_at,
            6: _migrate_add_habit_kind,
            7: _migrate_add_spare_days,
            8: _migrate_add_postponed_to,
            9: _migrate_add_finance_enabled,
        }
        for target in range(version + 1, CURRENT_SCHEMA_VERSION + 1):
            migration = migrations.get(target)
            if migration is not None:
                await migration(self)
            logger.info("Применена миграция схемы → v%s", target)
        await self._set_version(CURRENT_SCHEMA_VERSION)

    # --------------------------- Пользователи и seed ---------------------------

    async def ensure_user(
        self,
        user_id: int,
        username: str | None = None,
        timezone_name: str | None = None,
        morning_time: str | None = None,
        evening_time: str | None = None,
    ) -> aiosqlite.Row:
        """Создать пользователя при первом обращении (с seed категорий) или обновить username."""
        settings = get_settings()
        row = await self.fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))
        if row is None:
            await self.execute(
                """
                INSERT INTO users (user_id, username, monthly_budget, timezone,
                                   morning_time, evening_time, created_at)
                VALUES (?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    username,
                    timezone_name or settings.timezone,
                    morning_time or settings.morning_time,
                    evening_time or settings.evening_time,
                    utcnow_iso(),
                ),
            )
            await self.seed_categories(user_id)
            logger.info("Создан пользователь %s", user_id)
            row = await self.fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))
        elif username and row["username"] != username:
            await self.execute(
                "UPDATE users SET username = ? WHERE user_id = ?", (username, user_id)
            )
            row = await self.fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))
        assert row is not None
        return row

    async def seed_categories(self, user_id: int) -> None:
        """Засеять стартовый набор категорий для пользователя."""
        rows = [(user_id, name, icon, ctype, keywords) for name, icon, ctype, keywords in DEFAULT_CATEGORIES]
        await self.executemany(
            "INSERT INTO categories (user_id, name, icon, type, keywords) VALUES (?, ?, ?, ?, ?)",
            rows,
        )

    async def all_users(self) -> list[aiosqlite.Row]:
        return await self.fetchall("SELECT * FROM users")

    # --------------------------- Идемпотентность уведомлений ---------------------------

    async def was_notified(self, user_id: int, key: str, period: str) -> bool:
        row = await self.fetchone(
            "SELECT 1 FROM notification_log WHERE user_id = ? AND key = ? AND period = ?",
            (user_id, key, period),
        )
        return row is not None

    async def mark_notified(self, user_id: int, key: str, period: str) -> bool:
        """Записать факт уведомления. Возвращает True, если записи ещё не было."""
        async with self._lock:
            cursor = await self.conn.execute(
                "INSERT OR IGNORE INTO notification_log (user_id, key, period, created_at) VALUES (?, ?, ?, ?)",
                (user_id, key, period, utcnow_iso()),
            )
            await self.conn.commit()
            return cursor.rowcount > 0


_db: Database | None = None


def get_db() -> Database:
    """Синглтон БД (создаётся лениво из настроек)."""
    global _db
    if _db is None:
        _db = Database(get_settings().db_path)
    return _db


async def init_database() -> Database:
    """Подключиться и инициализировать схему (вызывается на старте приложения)."""
    db = get_db()
    await db.connect()
    await db.init()
    return db
