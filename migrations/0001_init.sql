-- LOPS — начальная схема БД (v1)
-- Справочный SQL; фактическая инициализация выполняется core/database.py (SCHEMA_SQL).

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    user_id        INTEGER PRIMARY KEY,
    username       TEXT,
    monthly_budget INTEGER NOT NULL DEFAULT 0,
    timezone       TEXT NOT NULL DEFAULT 'Asia/Krasnoyarsk',
    morning_time   TEXT NOT NULL DEFAULT '10:00',
    evening_time   TEXT NOT NULL DEFAULT '23:00',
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
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id            INTEGER NOT NULL,
    title              TEXT NOT NULL,
    amount             INTEGER NOT NULL,
    category_id        INTEGER,
    day_of_month       INTEGER NOT NULL DEFAULT 1,
    remind_days_before INTEGER NOT NULL DEFAULT 2,
    last_paid_month    TEXT,
    is_active          INTEGER NOT NULL DEFAULT 1,
    type               TEXT NOT NULL DEFAULT 'expense',
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS habits (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    title          TEXT NOT NULL,
    icon           TEXT NOT NULL DEFAULT '',
    habit_type     TEXT NOT NULL DEFAULT 'boolean',
    target_value   INTEGER NOT NULL DEFAULT 1,
    step_value     INTEGER NOT NULL DEFAULT 1,
    min_value      INTEGER NOT NULL DEFAULT 0,
    unit           TEXT NOT NULL DEFAULT '',
    schedule_type  TEXT NOT NULL DEFAULT 'daily',
    schedule_value TEXT NOT NULL DEFAULT '[]',
    remind_times   TEXT NOT NULL DEFAULT '[]',
    is_archived    INTEGER NOT NULL DEFAULT 0,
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

CREATE TABLE IF NOT EXISTS routines (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title   TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS routine_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    routine_id INTEGER NOT NULL,
    habit_id   INTEGER NOT NULL,
    sort       INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY (routine_id) REFERENCES routines(id),
    FOREIGN KEY (habit_id) REFERENCES habits(id)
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

CREATE INDEX IF NOT EXISTS idx_transactions_user_created ON transactions(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_transactions_user_deleted ON transactions(user_id, is_deleted);
CREATE INDEX IF NOT EXISTS idx_habit_logs_user_date ON habit_logs(user_id, log_date);
CREATE INDEX IF NOT EXISTS idx_categories_user ON categories(user_id, type);
CREATE INDEX IF NOT EXISTS idx_notification_log_lookup ON notification_log(user_id, key, period);
CREATE INDEX IF NOT EXISTS idx_nutrition_user_date ON nutrition_log(user_id, log_date);
CREATE INDEX IF NOT EXISTS idx_debts_user_status ON debts(user_id, status);

INSERT INTO schema_version (version) VALUES (1);
