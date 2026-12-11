"""Проверка серий (streak) для всех типов привычек и расписаний."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from core import database
from core.database import Database
from core.timeutil import local_date
from modules import habits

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


async def _mk(**kw):
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    kw.setdefault("title", "H")
    return await habits.create_habit(1, **kw)


# --------------------------- daily + counter ---------------------------


async def test_daily_counter_target_today(db) -> None:
    hid = await _mk(habit_type=habits.COUNTER, target_value=30, unit="мин")
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE, value=70)
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 1


async def test_daily_counter_two_days(db) -> None:
    hid = await _mk(habit_type=habits.COUNTER, target_value=30)
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE, value=30)
    await habits.log_habit(1, hid, _d(1), habits.STATUS_DONE, value=30)
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 2


async def test_daily_counter_today_not_reached_yesterday_reached(db) -> None:
    hid = await _mk(habit_type=habits.COUNTER, target_value=30)
    await habits.log_habit(1, hid, _d(0), habits.STATUS_PROGRESS, value=10)
    await habits.log_habit(1, hid, _d(1), habits.STATUS_DONE, value=30)
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 1


async def test_daily_counter_nothing(db) -> None:
    hid = await _mk(habit_type=habits.COUNTER, target_value=30)
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 0


# --------------------------- daily + boolean ---------------------------


async def test_daily_boolean_done_today(db) -> None:
    hid = await _mk(habit_type=habits.BOOLEAN)
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 1


async def test_daily_boolean_yesterday_only(db) -> None:
    hid = await _mk(habit_type=habits.BOOLEAN)
    await habits.log_habit(1, hid, _d(1), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 1


async def test_daily_boolean_broken(db) -> None:
    hid = await _mk(habit_type=habits.BOOLEAN)
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE)
    await habits.log_habit(1, hid, _d(1), habits.STATUS_DONE)
    # пропуск позавчера → серия только 2
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 2


# --------------------------- weekly_target ---------------------------


async def test_weekly_target_one_done_today(db) -> None:
    hid = await _mk(
        habit_type=habits.BOOLEAN, schedule_type=habits.WEEKLY_TARGET, schedule_value=1
    )
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 1


async def test_weekly_target_two_not_met_this_week(db) -> None:
    hid = await _mk(
        habit_type=habits.BOOLEAN, schedule_type=habits.WEEKLY_TARGET, schedule_value=2
    )
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    # цель недели (2) не достигнута → 0
    assert await habits.compute_streak(1, habit) == 0


async def test_weekly_progress_value(db) -> None:
    hid = await _mk(
        habit_type=habits.BOOLEAN, schedule_type=habits.WEEKLY_TARGET, schedule_value=3
    )
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    assert await habits.weekly_progress(1, habit) == (1, 3)


async def test_weekly_progress_none_for_daily(db) -> None:
    hid = await _mk(habit_type=habits.BOOLEAN)
    habit = await habits.get_habit(1, hid)
    assert await habits.weekly_progress(1, habit) is None


# --------------------------- avoid ---------------------------


async def test_avoid_done_today(db) -> None:
    hid = await _mk(habit_type=habits.AVOID)
    await database.get_db().execute(
        "UPDATE habits SET created_at = ? WHERE id = ?", (_d(0) + "T00:00:00+00:00", hid)
    )
    await habits.log_habit(1, hid, _d(0), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    assert await habits.compute_streak(1, habit) == 1
