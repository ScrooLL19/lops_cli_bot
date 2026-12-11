"""Тесты запасных дней (заморозка серий).

Проверяют схему v7 (`habits.auto_freeze`, `habit_logs.auto`), начисление запасных
за активные дни, авто-заморозку пропущенных дней и учёт ручной заморозки.
"""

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


async def _user() -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")


async def _mk(**kw) -> int:
    await _user()
    kw.setdefault("title", "H")
    kw.setdefault("habit_type", habits.BOOLEAN)
    return await habits.create_habit(1, **kw)


async def test_spare_status_starts_empty(db) -> None:
    hid = await _mk()
    habit = await habits.get_habit(1, hid)
    st = await habits.spare_status(1, habit)
    assert st["earned"] == 0
    assert st["available"] == 0
    assert st["to_next"] == habits.SPARE_EVERY
    assert st["at_max"] is False


async def test_spare_earned_after_seven_active_days(db) -> None:
    hid = await _mk()
    for off in range(0, 7):
        await habits.log_habit(1, hid, _d(off), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    st = await habits.spare_status(1, habit)
    assert st["earned"] == 1
    assert st["available"] == 1
    assert st["progress"] == 0


async def test_spare_max_is_three(db) -> None:
    hid = await _mk()
    for off in range(0, 21):
        await habits.log_habit(1, hid, _d(off), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    st = await habits.spare_status(1, habit)
    assert st["earned"] == habits.SPARE_MAX
    assert st["at_max"] is True


async def test_manual_freeze_does_not_use_spare(db) -> None:
    hid = await _mk()
    for off in range(8, 15):
        await habits.log_habit(1, hid, _d(off), habits.STATUS_DONE)
    await habits.log_habit(1, hid, _d(1), habits.STATUS_FROZEN)  # ручная заморозка
    habit = await habits.get_habit(1, hid)
    st = await habits.spare_status(1, habit)
    assert st["available"] == 1


async def test_auto_freeze_toggle_persisted(db) -> None:
    hid = await _mk()
    await habits.update_habit(1, hid, auto_freeze=1)
    habit = await habits.get_habit(1, hid)
    assert int(habit["auto_freeze"]) == 1


async def test_reconcile_noop_without_auto(db) -> None:
    hid = await _mk()
    for off in range(8, 15):
        await habits.log_habit(1, hid, _d(off), habits.STATUS_DONE)
    habit = await habits.get_habit(1, hid)
    assert await habits.reconcile_spares(1, habit) == 0


async def test_reconcile_freezes_missed_day(db) -> None:
    hid = await _mk(schedule_value=[0, 1, 2, 3, 4, 5, 6])
    for off in range(8, 15):
        await habits.log_habit(1, hid, _d(off), habits.STATUS_DONE)
    await habits.update_habit(1, hid, auto_freeze=1)
    habit = await habits.get_habit(1, hid)
    assert (await habits.spare_status(1, habit))["available"] == 1

    frozen = await habits.reconcile_spares(1, habit)
    assert frozen == 1

    st = await habits.spare_status(1, habit)
    assert st["available"] == 0
    assert st["used"] == 1
    rows = await db.fetchall(
        "SELECT auto FROM habit_logs WHERE habit_id = ? AND status = ?",
        (hid, habits.STATUS_FROZEN),
    )
    assert len(rows) == 1
    assert int(rows[0]["auto"]) == 1
