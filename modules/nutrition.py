"""Доменный модуль питания (учёт КБЖУ).

Записи приёмов пищи, дневная норма КБЖУ и сводка за день.
Значения КБЖУ хранятся в «человеческих» единицах (ккал и граммы), не в копейках.
"""

from __future__ import annotations

from core.database import get_db, utcnow_iso
from core.logging import get_logger
from core.timeutil import local_date

logger = get_logger(__name__)

MEALS = ("breakfast", "lunch", "dinner", "snack", "other")
MEAL_LABELS = {
    "breakfast": "Завтрак",
    "lunch": "Обед",
    "dinner": "Ужин",
    "snack": "Перекус",
    "other": "Прочее",
}

NUTRIENT_FIELDS = ("calories", "protein", "fat", "carbs")


async def _user_tz(user_id: int) -> str:
    row = await get_db().fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    return row["timezone"] if row else "Asia/Krasnoyarsk"


async def today_str(user_id: int) -> str:
    """Локальная дата пользователя (YYYY-MM-DD)."""
    return local_date(await _user_tz(user_id)).isoformat()


# --------------------------- Норма КБЖУ ---------------------------


async def get_targets(user_id: int) -> dict:
    """Дневная норма КБЖУ (нули, если не задана)."""
    row = await get_db().fetchone(
        "SELECT * FROM nutrition_targets WHERE user_id = ?", (user_id,)
    )
    if row:
        return dict(row)
    return {"user_id": user_id, "calories": 0.0, "protein": 0.0, "fat": 0.0, "carbs": 0.0}


async def set_targets(user_id: int, **fields) -> None:
    """Установить/обновить дневную норму КБЖУ."""
    data = {k: float(v) for k, v in fields.items() if k in NUTRIENT_FIELDS and v is not None}
    db = get_db()
    existing = await db.fetchone(
        "SELECT user_id FROM nutrition_targets WHERE user_id = ?", (user_id,)
    )
    if existing is None:
        await db.execute(
            "INSERT INTO nutrition_targets (user_id, calories, protein, fat, carbs) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                user_id,
                data.get("calories", 0),
                data.get("protein", 0),
                data.get("fat", 0),
                data.get("carbs", 0),
            ),
        )
        return
    if not data:
        return
    assignments = ", ".join(f"{key} = ?" for key in data)
    await db.execute(
        f"UPDATE nutrition_targets SET {assignments} WHERE user_id = ?",
        list(data.values()) + [user_id],
    )


# --------------------------- Записи еды ---------------------------


async def add_entry(
    user_id: int,
    name: str,
    calories: float = 0,
    protein: float = 0,
    fat: float = 0,
    carbs: float = 0,
    weight: float = 0,
    meal: str = "other",
    log_date: str | None = None,
) -> int:
    """Добавить запись о приёме пищи."""
    db = get_db()
    log_date = log_date or await today_str(user_id)
    meal = meal if meal in MEAL_LABELS else "other"
    return await db.execute_returning_id(
        """
        INSERT INTO nutrition_log
            (user_id, log_date, meal, name, weight, calories, protein, fat, carbs, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            log_date,
            meal,
            name,
            float(weight),
            float(calories),
            float(protein),
            float(fat),
            float(carbs),
            utcnow_iso(),
        ),
    )


async def get_entries(user_id: int, log_date: str) -> list[dict]:
    rows = await get_db().fetchall(
        "SELECT * FROM nutrition_log WHERE user_id = ? AND log_date = ? ORDER BY id",
        (user_id, log_date),
    )
    return [dict(row) for row in rows]


async def get_entry(user_id: int, entry_id: int) -> dict | None:
    row = await get_db().fetchone(
        "SELECT * FROM nutrition_log WHERE id = ? AND user_id = ?", (entry_id, user_id)
    )
    return dict(row) if row else None


async def delete_entry(user_id: int, entry_id: int) -> bool:
    db = get_db()
    row = await db.fetchone(
        "SELECT id FROM nutrition_log WHERE id = ? AND user_id = ?", (entry_id, user_id)
    )
    if not row:
        return False
    await db.execute(
        "DELETE FROM nutrition_log WHERE id = ? AND user_id = ?", (entry_id, user_id)
    )
    return True


async def day_summary(user_id: int, log_date: str | None = None) -> dict:
    """Сводка за день: записи, итоги КБЖУ, норма и процент выполнения."""
    log_date = log_date or await today_str(user_id)
    entries = await get_entries(user_id, log_date)

    totals = {field: 0.0 for field in NUTRIENT_FIELDS}
    for entry in entries:
        for field in NUTRIENT_FIELDS:
            totals[field] += float(entry.get(field) or 0)

    raw_targets = await get_targets(user_id)
    targets = {field: float(raw_targets.get(field) or 0) for field in NUTRIENT_FIELDS}
    percent = {
        field: (round(totals[field] / targets[field] * 100) if targets[field] else 0)
        for field in NUTRIENT_FIELDS
    }
    return {
        "date": log_date,
        "entries": entries,
        "totals": totals,
        "targets": targets,
        "percent": percent,
    }
