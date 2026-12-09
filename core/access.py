"""Управление доступом: whitelist пользователей в БД + заявки на доступ.

Whitelist хранится в таблице `allowed_users` (управляется из Mini App админом).
При первом старте, если таблица пуста, засевается из `.env` ALLOWED_USERS.
Пустой whitelist (и пустой `.env`) = доступ всем (dev-режим).

Заявки от незнакомцев хранятся в `access_requests` (дедуп по `user_id`);
админу уведомления НЕ отправляются — он видит их счётчиком в Mini App.
"""

from __future__ import annotations

from core.config import get_settings
from core.database import get_db, utcnow_iso
from core.logging import get_logger

logger = get_logger(__name__)

_allowed_ids: set[int] = set()
_allowed_names: set[str] = set()
_loaded = False


def normalize_username(username: str | None) -> str:
    """Нормализовать @username (без @ и пробелов, в нижнем регистре)."""
    return (username or "").strip().lstrip("@").strip().lower()


def _split_env_users(raw: str) -> tuple[set[int], set[str]]:
    ids: set[int] = set()
    names: set[str] = set()
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        if part.isdigit():
            ids.add(int(part))
        else:
            names.add(normalize_username(part))
    return ids, names


async def reload() -> None:
    """Перечитать whitelist из БД в память."""
    global _allowed_ids, _allowed_names, _loaded
    rows = await get_db().fetchall(
        "SELECT user_id, username FROM allowed_users WHERE is_active = 1"
    )
    _allowed_ids = {int(r["user_id"]) for r in rows if r["user_id"] is not None}
    _allowed_names = {normalize_username(r["username"]) for r in rows if r["username"]}
    _loaded = True


async def ensure_seeded() -> None:
    """Засеять whitelist из `.env` при первом старте и загрузить в память."""
    settings = get_settings()
    row = await get_db().fetchone("SELECT COUNT(*) AS cnt FROM allowed_users")
    if row is not None and int(row["cnt"]) == 0:
        ids, names = _split_env_users(settings.allowed_users)
        db = get_db()
        now = utcnow_iso()
        for uid in ids:
            await db.execute(
                "INSERT OR IGNORE INTO allowed_users (user_id, created_at) VALUES (?, ?)",
                (uid, now),
            )
        for name in names:
            await db.execute(
                "INSERT INTO allowed_users (user_id, username, created_at) VALUES (NULL, ?, ?)",
                (name, now),
            )
        if ids or names:
            logger.info("Whitelist засеян из .env: %d ID, %d username", len(ids), len(names))
    await reload()


def is_allowed(user_id: int, username: str | None = None) -> bool:
    """Проверить доступ по whitelist (из памяти). Пустой whitelist = доступ всем."""
    settings = get_settings()
    if not _loaded:
        return settings.is_user_allowed(user_id, username)
    if not _allowed_ids and not _allowed_names:
        return True
    if user_id in _allowed_ids:
        return True
    if username and normalize_username(username) in _allowed_names:
        return True
    return False


# --------------------------- Управление (админ) ---------------------------


async def list_users() -> list[dict]:
    rows = await get_db().fetchall(
        "SELECT * FROM allowed_users ORDER BY is_active DESC, created_at"
    )
    return [dict(row) for row in rows]


async def get_user(entry_id: int) -> dict | None:
    """Вернуть запись whitelist по её id (или None)."""
    row = await get_db().fetchone("SELECT * FROM allowed_users WHERE id = ?", (entry_id,))
    return dict(row) if row else None


async def add_user(
    user_id: int | None, username: str | None, added_by: int | None = None
) -> int:
    """Добавить/активировать пользователя. Возвращает id записи."""
    db = get_db()
    uid = int(user_id) if user_id else None
    name = normalize_username(username) or None
    if uid is not None:
        existing = await db.fetchone("SELECT id FROM allowed_users WHERE user_id = ?", (uid,))
        if existing:
            await db.execute(
                "UPDATE allowed_users SET is_active = 1, username = COALESCE(?, username) WHERE id = ?",
                (name, existing["id"]),
            )
            await reload()
            return int(existing["id"])
    new_id = await db.execute_returning_id(
        "INSERT INTO allowed_users (user_id, username, added_by, created_at) VALUES (?, ?, ?, ?)",
        (uid, name, added_by, utcnow_iso()),
    )
    await reload()
    return new_id


async def remove_user(entry_id: int) -> None:
    await get_db().execute("DELETE FROM allowed_users WHERE id = ?", (entry_id,))
    await reload()


# --------------------------- Заявки на доступ ---------------------------


async def record_request(user_id: int, username: str | None) -> None:
    """Записать заявку на доступ (дедуп по user_id, без уведомлений админу)."""
    if not get_settings().access_requests_enabled:
        return
    now = utcnow_iso()
    db = get_db()
    await db.execute(
        "INSERT INTO access_requests (user_id, username, first_seen, last_seen) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, last_seen = excluded.last_seen",
        (user_id, normalize_username(username) or None, now, now),
    )
    # чистим старые заявки (старше 30 дней), чтобы таблица не росла
    await db.execute(
        "DELETE FROM access_requests WHERE status = 'pending' AND last_seen < datetime('now', '-30 days')"
    )


async def list_requests() -> list[dict]:
    rows = await get_db().fetchall(
        "SELECT * FROM access_requests WHERE status = 'pending' ORDER BY last_seen DESC"
    )
    return [dict(row) for row in rows]


async def clear_request(user_id: int, status: str = "approved") -> None:
    await get_db().execute(
        "UPDATE access_requests SET status = ? WHERE user_id = ?", (status, user_id)
    )
