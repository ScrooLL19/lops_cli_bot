"""Тесты трёх типов записей (привычка / периодическая задача / задача) и дневного вида.

Проверяют схему v6 (`habits.kind`), расписание `once`, включение задач в чек-лист,
гейтинг аналитики по `kind` и расчёт трат за произвольный день (`spending_for`).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import pytest

from core import database
from core.database import Database
from core.timeutil import local_date
from modules import finance, habits

TODAY = local_date("UTC")


def _d(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


@pytest.fixture
async def db(tmp_path: Path):
    test_db = Database(tmp_path / "lops_test.db")
    await test_db.connect()
    await test_db.init()
    database._db = test_db
    try:
        yield test_db
    finally:
        await test_db.close()
        database._db = None


async def _user() -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")


# --------------------------- схема и создание ---------------------------


async def test_default_kind_is_habit(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Вода", habit_type=habits.COUNTER, target_value=8)
    habit = await habits.get_habit(1, hid)
    assert habit["kind"] == habits.KIND_HABIT


async def test_create_task_uses_once_schedule(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "К врачу", kind=habits.KIND_TASK)
    task = await habits.get_habit(1, hid)
    assert task["kind"] == habits.KIND_TASK
    assert task["schedule_type"] == habits.ONCE
    assert task["habit_type"] == habits.BOOLEAN
    assert task["schedule_value"] == TODAY.isoformat()


async def test_create_recurring_task_is_boolean_daily(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Уборка", kind=habits.KIND_RECURRING_TASK)
    item = await habits.get_habit(1, hid)
    assert item["kind"] == habits.KIND_RECURRING_TASK
    assert item["schedule_type"] == habits.DAILY
    assert item["habit_type"] == habits.BOOLEAN


async def test_task_ignores_counter_target(db) -> None:
    """Даже если передать цель, задача остаётся простой отметкой."""
    await _user()
    hid = await habits.create_habit(
        1, "Разово", kind=habits.KIND_TASK, habit_type=habits.COUNTER, target_value=99
    )
    task = await habits.get_habit(1, hid)
    assert task["habit_type"] == habits.BOOLEAN
    assert task["target_value"] == 1


# --------------------------- расписание once ---------------------------


async def test_is_scheduled_on_once_only_its_date(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Задача", kind=habits.KIND_TASK)
    task = await habits.get_habit(1, hid)
    assert habits.is_scheduled_on(task, TODAY) is True
    assert habits.is_scheduled_on(task, TODAY + timedelta(days=1)) is False
    assert habits.is_scheduled_on(task, TODAY - timedelta(days=1)) is False


async def test_task_not_resurfaces_other_day(db) -> None:
    """Просроченная разовая задача не всплывает в другие дни."""
    await _user()
    hid = await habits.create_habit(1, "Задача", kind=habits.KIND_TASK, schedule_value=_d(2))
    on_day = await habits.habits_for_date(1, TODAY - timedelta(days=2))
    other = await habits.habits_for_date(1, TODAY)
    assert [h["id"] for h in on_day] == [hid]
    assert other == []


# --------------------------- чек-лист дня ---------------------------


async def test_checklist_for_date_includes_tasks(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Привычка", habit_type=habits.BOOLEAN)
    tid = await habits.create_habit(1, "Задача", kind=habits.KIND_TASK)
    items = await habits.checklist_for_date(1, TODAY)
    ids = {it["id"] for it in items}
    assert {hid, tid} <= ids


async def test_streak_zero_for_tasks(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Задача", kind=habits.KIND_TASK)
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE)
    task = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, task) == 0


async def test_get_habits_kinds_filter(db) -> None:
    await _user()
    await habits.create_habit(1, "Привычка", habit_type=habits.BOOLEAN)
    await habits.create_habit(1, "Задача", kind=habits.KIND_TASK)
    only_habits = await habits.get_habits(1, kinds=(habits.KIND_HABIT,))
    assert [h["kind"] for h in only_habits] == [habits.KIND_HABIT]


async def test_calendar_excludes_tasks(db) -> None:
    await _user()
    await habits.create_habit(1, "Привычка", habit_type=habits.BOOLEAN)
    await habits.create_habit(1, "Задача", kind=habits.KIND_TASK)
    cal = await habits.month_calendar(1, TODAY.strftime("%Y-%m"))
    assert len(cal["habits"]) == 1


# --------------------------- траты за произвольный день ---------------------------


async def test_spending_for_selected_date(db) -> None:
    await _user()
    today_iso = datetime.combine(TODAY, time(12, 0), tzinfo=timezone.utc).isoformat()
    yest_iso = datetime.combine(
        TODAY - timedelta(days=1), time(12, 0), tzinfo=timezone.utc
    ).isoformat()
    await db.execute(
        "INSERT INTO transactions (user_id, type, amount, comment, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (1, "expense", 1000, "", today_iso),
    )
    await db.execute(
        "INSERT INTO transactions (user_id, type, amount, comment, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (1, "expense", 500, "", yest_iso),
    )
    today_sum = await finance.spending_for(1, TODAY.isoformat())
    yest_sum = await finance.spending_for(1, (TODAY - timedelta(days=1)).isoformat())
    assert today_sum["expense"] == 1000
    assert yest_sum["expense"] == 500


# --------------------------- состояние задач (архив) ---------------------------


async def test_task_closure_active(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Сегодня", kind=habits.KIND_TASK)
    task = await habits.get_habit(1, hid)
    state = await habits.task_closure(1, task)
    assert state == {"is_done": False, "is_overdue": False, "days_overdue": 0}


async def test_task_closure_done(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Готово", kind=habits.KIND_TASK)
    await habits.log_habit(1, hid, TODAY.isoformat(), habits.STATUS_DONE)
    task = await habits.get_habit(1, hid)
    state = await habits.task_closure(1, task)
    assert state["is_done"] is True
    assert state["is_overdue"] is False


async def test_task_closure_overdue(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Просрочена", kind=habits.KIND_TASK, schedule_value=_d(3))
    task = await habits.get_habit(1, hid)
    state = await habits.task_closure(1, task)
    assert state["is_done"] is False
    assert state["is_overdue"] is True
    assert state["days_overdue"] == 3


async def test_task_closure_recurring_is_empty(db) -> None:
    await _user()
    hid = await habits.create_habit(1, "Повтор", kind=habits.KIND_RECURRING_TASK)
    item = await habits.get_habit(1, hid)
    state = await habits.task_closure(1, item)
    assert state == {"is_done": False, "is_overdue": False, "days_overdue": 0}
