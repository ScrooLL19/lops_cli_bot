"""Доменный модуль питания (учёт КБЖУ).

Записи приёмов пищи, дневная норма КБЖУ и сводка за день.
Значения КБЖУ хранятся в «человеческих» единицах (ккал и граммы), не в копейках.
"""

from __future__ import annotations

from datetime import timedelta

from core.database import DEFAULT_FOOD_PRODUCTS, get_db, utcnow_iso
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


# --------------------------- Справочник продуктов ---------------------------


def scale_macros(product: dict, weight_g: float) -> dict:
    """Пересчитать КБЖУ продукта (на 100 г) на заданный вес в граммах."""
    factor = float(weight_g or 0) / 100.0
    return {
        field: round(float(product.get(field) or 0) * factor, 1) for field in NUTRIENT_FIELDS
    }


async def list_products(user_id: int, query: str | None = None) -> list[dict]:
    """Список продуктов пользователя (с автосидом стандартного набора при первом обращении)."""
    db = get_db()
    row = await db.fetchone(
        "SELECT COUNT(*) AS cnt FROM food_products WHERE user_id = ?", (user_id,)
    )
    if row is not None and int(row["cnt"]) == 0:
        now = utcnow_iso()
        await db.executemany(
            "INSERT INTO food_products (user_id, name, calories, protein, fat, carbs, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(user_id, name, cal, p, f, c, now) for name, cal, p, f, c in DEFAULT_FOOD_PRODUCTS],
        )
    sql = "SELECT * FROM food_products WHERE user_id = ? AND is_archived = 0"
    params: list = [user_id]
    if query and query.strip():
        sql += " AND LOWER(name) LIKE ?"
        params.append(f"%{query.strip().lower()}%")
    sql += " ORDER BY name"
    rows = await db.fetchall(sql, params)
    return [dict(r) for r in rows]


async def get_product(user_id: int, product_id: int) -> dict | None:
    row = await get_db().fetchone(
        "SELECT * FROM food_products WHERE id = ? AND user_id = ?", (product_id, user_id)
    )
    return dict(row) if row else None


async def create_product(
    user_id: int,
    name: str,
    calories: float = 0,
    protein: float = 0,
    fat: float = 0,
    carbs: float = 0,
) -> int:
    return await get_db().execute_returning_id(
        "INSERT INTO food_products (user_id, name, calories, protein, fat, carbs, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            user_id,
            name.strip(),
            float(calories),
            float(protein),
            float(fat),
            float(carbs),
            utcnow_iso(),
        ),
    )


async def delete_product(user_id: int, product_id: int) -> bool:
    db = get_db()
    row = await db.fetchone(
        "SELECT id FROM food_products WHERE id = ? AND user_id = ?", (product_id, user_id)
    )
    if not row:
        return False
    await db.execute(
        "DELETE FROM food_products WHERE id = ? AND user_id = ?", (product_id, user_id)
    )
    return True


# --------------------------- Учёт воды ---------------------------

DEFAULT_WATER_ML = 2000


async def get_water_target(user_id: int) -> dict:
    row = await get_db().fetchone("SELECT * FROM water_targets WHERE user_id = ?", (user_id,))
    if row:
        return dict(row)
    return {"user_id": user_id, "amount_ml": DEFAULT_WATER_ML}


async def set_water_target(user_id: int, amount_ml: int) -> None:
    amount = int(amount_ml)
    db = get_db()
    existing = await db.fetchone("SELECT user_id FROM water_targets WHERE user_id = ?", (user_id,))
    if existing is None:
        await db.execute(
            "INSERT INTO water_targets (user_id, amount_ml) VALUES (?, ?)", (user_id, amount)
        )
    else:
        await db.execute(
            "UPDATE water_targets SET amount_ml = ? WHERE user_id = ?", (amount, user_id)
        )


async def add_water(user_id: int, amount_ml: int, log_date: str | None = None) -> int:
    log_date = log_date or await today_str(user_id)
    return await get_db().execute_returning_id(
        "INSERT INTO water_log (user_id, log_date, amount_ml, created_at) VALUES (?, ?, ?, ?)",
        (user_id, log_date, int(amount_ml), utcnow_iso()),
    )


async def delete_water(user_id: int, entry_id: int) -> bool:
    db = get_db()
    row = await db.fetchone(
        "SELECT id FROM water_log WHERE id = ? AND user_id = ?", (entry_id, user_id)
    )
    if not row:
        return False
    await db.execute("DELETE FROM water_log WHERE id = ? AND user_id = ?", (entry_id, user_id))
    return True


async def water_summary(user_id: int, log_date: str | None = None) -> dict:
    log_date = log_date or await today_str(user_id)
    rows = await get_db().fetchall(
        "SELECT * FROM water_log WHERE user_id = ? AND log_date = ? ORDER BY id",
        (user_id, log_date),
    )
    entries = [dict(r) for r in rows]
    total = sum(int(e["amount_ml"]) for e in entries)
    target = int((await get_water_target(user_id))["amount_ml"])
    return {
        "date": log_date,
        "entries": entries,
        "total_ml": total,
        "target_ml": target,
        "percent": round(total / target * 100) if target else 0,
    }


# --------------------------- Дневник веса ---------------------------


async def list_weight(user_id: int, limit: int = 180) -> list[dict]:
    rows = await get_db().fetchall(
        "SELECT * FROM weight_log WHERE user_id = ? ORDER BY log_date DESC LIMIT ?",
        (user_id, limit),
    )
    return [dict(row) for row in rows]


async def set_weight(user_id: int, weight_kg: float, log_date: str | None = None) -> None:
    log_date = log_date or await today_str(user_id)
    db = get_db()
    existing = await db.fetchone(
        "SELECT id FROM weight_log WHERE user_id = ? AND log_date = ?", (user_id, log_date)
    )
    if existing:
        await db.execute(
            "UPDATE weight_log SET weight_kg = ?, created_at = ? WHERE id = ?",
            (float(weight_kg), utcnow_iso(), existing["id"]),
        )
    else:
        await db.execute(
            "INSERT INTO weight_log (user_id, log_date, weight_kg, created_at) VALUES (?, ?, ?, ?)",
            (user_id, log_date, float(weight_kg), utcnow_iso()),
        )


async def delete_weight(user_id: int, entry_id: int) -> bool:
    db = get_db()
    row = await db.fetchone(
        "SELECT id FROM weight_log WHERE id = ? AND user_id = ?", (entry_id, user_id)
    )
    if not row:
        return False
    await db.execute("DELETE FROM weight_log WHERE id = ? AND user_id = ?", (entry_id, user_id))
    return True


# --------------------------- Недельная сводка калорий ---------------------------


async def weekly_summary(user_id: int, days: int = 7) -> list[dict]:
    """Калории и БЖУ по дням за последние `days` дней (по возрастанию даты)."""
    tz_name = await _user_tz(user_id)
    today = local_date(tz_name)
    start = today - timedelta(days=days - 1)
    rows = await get_db().fetchall(
        "SELECT log_date, SUM(calories) AS calories, SUM(protein) AS protein, "
        "SUM(fat) AS fat, SUM(carbs) AS carbs "
        "FROM nutrition_log WHERE user_id = ? AND log_date >= ? "
        "GROUP BY log_date ORDER BY log_date",
        (user_id, start.isoformat()),
    )
    by_date = {r["log_date"]: r for r in rows}
    result = []
    for i in range(days):
        day = (start + timedelta(days=i)).isoformat()
        r = by_date.get(day)
        result.append(
            {
                "date": day,
                "calories": round(float(r["calories"] or 0)) if r else 0,
                "protein": round(float(r["protein"] or 0)) if r else 0,
                "fat": round(float(r["fat"] or 0)) if r else 0,
                "carbs": round(float(r["carbs"] or 0)) if r else 0,
            }
        )
    return result
