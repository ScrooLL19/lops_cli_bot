"""Доменный модуль привычек LOPS.

Типы boolean/counter/avoid, гибкие расписания (daily/weekly_target), логи,
серии (streaks), заморозка (freeze), минимальная версия, календарь, heatmap, рутины.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from core.database import get_db
from core.logging import get_logger
from core.timeutil import get_tz, local_date, local_now

logger = get_logger(__name__)

BOOLEAN = "boolean"
COUNTER = "counter"
AVOID = "avoid"

DAILY = "daily"
WEEKLY_TARGET = "weekly_target"

STATUS_DONE = "done"
STATUS_PROGRESS = "progress"
STATUS_SKIPPED = "skipped"
STATUS_FROZEN = "frozen"
STATUS_RELAPSE = "relapse"

HABIT_FIELDS = {
    "title",
    "icon",
    "habit_type",
    "target_value",
    "step_value",
    "min_value",
    "unit",
    "schedule_type",
    "schedule_value",
    "remind_times",
    "is_archived",
}

# Готовые шаблоны привычек для быстрого старта.
# schedule_value для daily — список дней недели (Пн=0 … Вс=6).
HABIT_TEMPLATES: list[dict] = [
    {"title": "Пить воду", "icon": "💧", "habit_type": COUNTER, "target_value": 8,
     "step_value": 1, "unit": "стаканов", "schedule_type": DAILY},
    {"title": "Зарядка", "icon": "🤸", "habit_type": BOOLEAN, "schedule_type": DAILY},
    {"title": "Медитация", "icon": "🧘", "habit_type": COUNTER, "target_value": 10,
     "step_value": 1, "unit": "мин", "schedule_type": DAILY},
    {"title": "Чтение", "icon": "📚", "habit_type": COUNTER, "target_value": 30,
     "step_value": 5, "unit": "мин", "schedule_type": DAILY},
    {"title": "Шаги", "icon": "🚶", "habit_type": COUNTER, "target_value": 8000,
     "step_value": 1000, "unit": "шагов", "schedule_type": DAILY},
    {"title": "Спорт", "icon": "🏋️", "habit_type": BOOLEAN, "schedule_type": DAILY,
     "schedule_value": [0, 2, 4]},
    {"title": "Без сахара", "icon": "🚫", "habit_type": AVOID, "schedule_type": DAILY},
    {"title": "Английский", "icon": "🇬🇧", "habit_type": COUNTER, "target_value": 15,
     "step_value": 5, "unit": "мин", "schedule_type": DAILY},
    {"title": "Дневник", "icon": "📝", "habit_type": BOOLEAN, "schedule_type": DAILY},
    {"title": "Сон 7+ часов", "icon": "😴", "habit_type": BOOLEAN, "schedule_type": DAILY},
]


async def _user_tz(user_id: int) -> str:
    row = await get_db().fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    return row["timezone"] if row else "Asia/Krasnoyarsk"


def _decode_habit(row) -> dict:
    habit = dict(row)
    habit["schedule_value"] = json.loads(habit["schedule_value"] or "[]")
    habit["remind_times"] = json.loads(habit["remind_times"] or "[]")
    return habit


# --------------------------- CRUD ---------------------------


async def get_habits(user_id: int, include_archived: bool = False) -> list[dict]:
    sql = "SELECT * FROM habits WHERE user_id = ?"
    if not include_archived:
        sql += " AND is_archived = 0"
    sql += " ORDER BY id"
    rows = await get_db().fetchall(sql, (user_id,))
    return [_decode_habit(row) for row in rows]


async def get_habit(user_id: int, habit_id: int) -> dict | None:
    row = await get_db().fetchone(
        "SELECT * FROM habits WHERE id = ? AND user_id = ?", (habit_id, user_id)
    )
    return _decode_habit(row) if row else None


async def create_habit(
    user_id: int,
    title: str,
    icon: str = "",
    habit_type: str = BOOLEAN,
    target_value: int = 1,
    step_value: int = 1,
    min_value: int = 0,
    unit: str = "",
    schedule_type: str = DAILY,
    schedule_value: list | int | None = None,
    remind_times: list[str] | None = None,
) -> int:
    if schedule_value is None:
        schedule_value = list(range(7)) if schedule_type == DAILY else 3
    return await get_db().execute_returning_id(
        """
        INSERT INTO habits (user_id, title, icon, habit_type, target_value, step_value,
                            min_value, unit, schedule_type, schedule_value, remind_times)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            title,
            icon,
            habit_type,
            target_value,
            step_value,
            min_value,
            unit,
            schedule_type,
            json.dumps(schedule_value),
            json.dumps(remind_times or []),
        ),
    )


async def update_habit(user_id: int, habit_id: int, **fields) -> None:
    data = {k: v for k, v in fields.items() if k in HABIT_FIELDS}
    if not data:
        return
    if "schedule_value" in data:
        data["schedule_value"] = json.dumps(data["schedule_value"])
    if "remind_times" in data:
        data["remind_times"] = json.dumps(data["remind_times"])
    assignments = ", ".join(f"{key} = ?" for key in data)
    params = list(data.values()) + [habit_id, user_id]
    await get_db().execute(f"UPDATE habits SET {assignments} WHERE id = ? AND user_id = ?", params)


async def archive_habit(user_id: int, habit_id: int) -> None:
    await update_habit(user_id, habit_id, is_archived=1)


# --------------------------- Расписание ---------------------------


def is_scheduled_on(habit: dict, day: date) -> bool:
    """Запланирована ли привычка на конкретный день (для daily-расписания)."""
    if habit["schedule_type"] == DAILY:
        return day.weekday() in habit["schedule_value"]
    return True  # weekly_target — любой день


async def _count_done(habit_id: int, start: date, end: date) -> int:
    row = await get_db().fetchone(
        """
        SELECT COUNT(*) AS cnt FROM habit_logs
        WHERE habit_id = ? AND status IN ('done', 'frozen') AND log_date >= ? AND log_date <= ?
        """,
        (habit_id, start.isoformat(), end.isoformat()),
    )
    return int(row["cnt"] or 0) if row else 0


async def habits_for_date(user_id: int, target: date) -> list[dict]:
    """Привычки, запланированные на дату (с учётом weekly_target)."""
    habits = await get_habits(user_id)
    result = []
    for habit in habits:
        if habit["schedule_type"] == WEEKLY_TARGET:
            week_start = target - timedelta(days=target.weekday())
            done = await _count_done(habit["id"], week_start, week_start + timedelta(days=6))
            if done < int(habit["schedule_value"] or 1):
                result.append(habit)
        elif is_scheduled_on(habit, target):
            result.append(habit)
    return result


# --------------------------- Логи ---------------------------


async def get_log(habit_id: int, log_date: str) -> dict | None:
    row = await get_db().fetchone(
        "SELECT * FROM habit_logs WHERE habit_id = ? AND log_date = ?", (habit_id, log_date)
    )
    return dict(row) if row else None


async def log_habit(
    user_id: int,
    habit_id: int,
    log_date: str,
    status: str,
    value: int | None = None,
    note: str = "",
) -> dict:
    """Создать/обновить лог привычки (upsert по UNIQUE(habit_id, log_date))."""
    db = get_db()
    habit = await get_habit(user_id, habit_id)
    if habit is None:
        raise ValueError("Привычка не найдена")

    existing = await get_log(habit_id, log_date)
    if value is None:
        value = int(existing["value"]) if existing else 0
    # Для счётчика «выполнено» доводит значение до цели (кнопка «✓» = завершить).
    if habit["habit_type"] == COUNTER and status == STATUS_DONE:
        value = max(value, int(habit["target_value"] or 1))

    if existing:
        await db.execute(
            "UPDATE habit_logs SET value = ?, status = ?, note = ? WHERE habit_id = ? AND log_date = ?",
            (value, status, note or existing["note"], habit_id, log_date),
        )
    else:
        await db.execute(
            "INSERT INTO habit_logs (habit_id, user_id, log_date, value, status, note) VALUES (?, ?, ?, ?, ?, ?)",
            (habit_id, user_id, log_date, value, status, note),
        )
    assert (updated := await get_log(habit_id, log_date)) is not None
    return updated


def is_completed(habit: dict, log: dict | None) -> bool:
    """Выполнена ли привычка в этот день (для счётчика — ``value ≥ target``)."""
    if not log:
        return False
    if habit["habit_type"] == COUNTER:
        return int(log.get("value") or 0) >= int(habit["target_value"] or 1)
    return log.get("status") in (STATUS_DONE, STATUS_FROZEN)


async def increment_habit(
    user_id: int, habit_id: int, step: int | None = None, log_date: str | None = None
) -> dict:
    """Увеличить значение counter-привычки; ``done`` — только при достижении цели."""
    habit = await get_habit(user_id, habit_id)
    if habit is None:
        raise ValueError("Привычка не найдена")
    log_date = log_date or await local_date_str(user_id)
    existing = await get_log(habit_id, log_date)
    current = int(existing["value"]) if existing else 0
    increment = step if step is not None else int(habit["step_value"] or 1)
    new_value = current + increment
    target = int(habit["target_value"] or 1)
    status = STATUS_DONE if new_value >= target else STATUS_PROGRESS
    return await log_habit(user_id, habit_id, log_date, status, value=new_value)


async def local_date_str(user_id: int) -> str:
    tz_name = await _user_tz(user_id)
    return local_date(tz_name).isoformat()


# --------------------------- Серии (streak) ---------------------------


async def compute_streak(user_id: int, habit: dict) -> int:
    """Подсчёт непрерывной серии (для счётчика — по достижению цели)."""
    db = get_db()
    rows = await db.fetchall(
        "SELECT log_date, status, value FROM habit_logs WHERE habit_id = ?", (habit["id"],)
    )
    logs = {
        row["log_date"]: {"status": row["status"], "value": row["value"]} for row in rows
    }
    tz_name = await _user_tz(user_id)
    today = local_date(tz_name)

    if habit["habit_type"] == AVOID:
        streak = 0
        day = today
        for _ in range(365 * 5):
            log = logs.get(day.isoformat())
            if log and log["status"] == STATUS_RELAPSE:
                break
            streak += 1
            day -= timedelta(days=1)
        return streak

    if habit["schedule_type"] == WEEKLY_TARGET:
        target = int(habit["schedule_value"] or 1)
        # Считаем выполненные дни по неделям из уже загруженных логов (без N+1 запросов).
        week_done: dict[date, int] = {}
        for day_str, log in logs.items():
            if not is_completed(habit, log):
                continue
            try:
                logged = date.fromisoformat(day_str)
            except ValueError:
                continue
            week_start = logged - timedelta(days=logged.weekday())
            week_done[week_start] = week_done.get(week_start, 0) + 1

        current_week = today - timedelta(days=today.weekday())
        streak = 0
        week_start = current_week
        for _ in range(260):
            if week_done.get(week_start, 0) >= target:
                streak += 1
            elif week_start < current_week:
                break  # прошлая неделя не закрыта — серия прервана
            # текущая неделя ещё не закрыта — не прерываем
            week_start -= timedelta(days=7)
        return streak

    streak = 0
    day = today
    if is_scheduled_on(habit, day) and not is_completed(habit, logs.get(day.isoformat())):
        day -= timedelta(days=1)  # сегодня ещё не отмечено — не разрываем серию
    for _ in range(365 * 2):
        if is_scheduled_on(habit, day):
            if is_completed(habit, logs.get(day.isoformat())):
                streak += 1
            else:
                break
        day -= timedelta(days=1)
    return streak


# --------------------------- Календарь и heatmap ---------------------------


async def month_calendar(user_id: int, month: str | None = None) -> dict:
    """Календарь дисциплины за месяц по всем привычкам."""
    tz_name = await _user_tz(user_id)
    now = local_now(tz_name)
    if month:
        year, mon = (int(x) for x in month.split("-"))
    else:
        year, mon = now.year, now.month
    start = date(year, mon, 1)
    end = date(year + (mon == 12), (mon % 12) + 1, 1) - timedelta(days=1)

    habits = await get_habits(user_id)
    result = []
    for habit in habits:
        rows = await get_db().fetchall(
            "SELECT log_date, status, value FROM habit_logs WHERE habit_id = ? AND log_date >= ? AND log_date <= ?",
            (habit["id"], start.isoformat(), end.isoformat()),
        )
        result.append(
            {
                "id": habit["id"],
                "title": habit["title"],
                "icon": habit["icon"],
                "habit_type": habit["habit_type"],
                "target_value": habit["target_value"],
                "schedule_type": habit["schedule_type"],
                "schedule_value": habit["schedule_value"],
                "logs": {
                    row["log_date"]: {"status": row["status"], "value": row["value"]}
                    for row in rows
                },
            }
        )
    return {"year": year, "month": mon, "days": end.day, "habits": result}


async def heatmap(user_id: int, habit_id: int, month: str | None = None) -> dict:
    """Heatmap и % выполнения по одной привычке за месяц."""
    habit = await get_habit(user_id, habit_id)
    if habit is None:
        raise ValueError("Привычка не найдена")
    tz_name = await _user_tz(user_id)
    now = local_now(tz_name)
    if month:
        year, mon = (int(x) for x in month.split("-"))
    else:
        year, mon = now.year, now.month
    start = date(year, mon, 1)
    end = date(year + (mon == 12), (mon % 12) + 1, 1) - timedelta(days=1)

    rows = await get_db().fetchall(
        "SELECT log_date, status, value FROM habit_logs WHERE habit_id = ? AND log_date >= ? AND log_date <= ?",
        (habit_id, start.isoformat(), end.isoformat()),
    )
    logs = {
        row["log_date"]: {"status": row["status"], "value": row["value"]} for row in rows
    }

    cells = []
    scheduled = 0
    done = 0
    day = start
    while day <= end:
        if habit["schedule_type"] == DAILY and day.weekday() not in habit["schedule_value"]:
            day += timedelta(days=1)
            continue
        if day > now.date():
            break
        scheduled += 1
        log = logs.get(day.isoformat())
        completed = is_completed(habit, log)
        if completed:
            done += 1
        cells.append(
            {
                "date": day.isoformat(),
                "status": (log or {}).get("status"),
                "value": (log or {}).get("value"),
                "done": completed,
            }
        )
        day += timedelta(days=1)

    return {
        "cells": cells,
        "scheduled": scheduled,
        "done": done,
        "percent": round(done / scheduled * 100) if scheduled else 0,
        "habit_type": habit["habit_type"],
        "target": int(habit["target_value"] or 1),
    }


async def today_checklist(user_id: int) -> list[dict]:
    """Чек-лист привычек на сегодня с текущими логами и streak."""
    tz_name = await _user_tz(user_id)
    target = local_date(tz_name)
    habits = await habits_for_date(user_id, target)
    result = []
    for habit in habits:
        log = await get_log(habit["id"], target.isoformat())
        streak = await compute_streak(user_id, habit)
        result.append({**habit, "log": log, "streak": streak})
    return result


async def habits_due_now(user_id: int, local_dt: datetime | None = None) -> list[dict]:
    """Привычки, для которых наступило время напоминания."""
    tz_name = await _user_tz(user_id)
    local_dt = local_dt or local_now(tz_name)
    hhmm = local_dt.strftime("%H:%M")
    target = local_dt.date()

    result = []
    for habit in await habits_for_date(user_id, target):
        if hhmm not in habit["remind_times"]:
            continue
        log = await get_log(habit["id"], target.isoformat())
        if log and log["status"] in (STATUS_DONE, STATUS_FROZEN, STATUS_SKIPPED):
            continue
        if habit["habit_type"] == COUNTER and log and int(log["value"]) >= int(habit["target_value"]):
            continue
        result.append(habit)
    return result


# --------------------------- Рутины ---------------------------


async def get_routines(user_id: int) -> list[dict]:
    rows = await get_db().fetchall(
        "SELECT * FROM routines WHERE user_id = ? ORDER BY id", (user_id,)
    )
    routines = []
    for row in rows:
        items = await get_db().fetchall(
            "SELECT ri.habit_id, ri.sort, h.title, h.icon FROM routine_items ri "
            "JOIN habits h ON h.id = ri.habit_id WHERE ri.routine_id = ? ORDER BY ri.sort",
            (row["id"],),
        )
        routines.append({**dict(row), "items": [dict(i) for i in items]})
    return routines


async def create_routine(user_id: int, title: str, habit_ids: list[int]) -> int:
    db = get_db()
    routine_id = await db.execute_returning_id(
        "INSERT INTO routines (user_id, title) VALUES (?, ?)", (user_id, title)
    )
    await db.executemany(
        "INSERT INTO routine_items (routine_id, habit_id, sort) VALUES (?, ?, ?)",
        [(routine_id, hid, idx) for idx, hid in enumerate(habit_ids)],
    )
    return routine_id


async def delete_routine(user_id: int, routine_id: int) -> None:
    db = get_db()
    row = await db.fetchone(
        "SELECT id FROM routines WHERE id = ? AND user_id = ?", (routine_id, user_id)
    )
    if not row:
        return
    await db.execute("DELETE FROM routine_items WHERE routine_id = ?", (routine_id,))
    await db.execute("DELETE FROM routines WHERE id = ? AND user_id = ?", (routine_id, user_id))
