"""Тесты форматирования сообщений бота (вечерний чек-ин).

Проверяют, что незакрытые утренние привычки помечаются в вечернем чек-ине
маркером 🌅 и что сводка «не закрыто с утра» появляется только при их наличии.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bot import notifications
from core import database
from core.database import Database
from modules import habits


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


async def test_evening_checkin_marks_unclosed_morning(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    await habits.create_habit(1, "Сон 7+", part_of_day=habits.MORNING)
    await habits.create_habit(1, "Чтение", part_of_day=habits.ANYTIME)
    text, _kb = await notifications.format_evening_checkin(1)
    assert "🌅" in text
    assert "не закрыто с утра" in text


async def test_evening_checkin_no_morning_marker_when_done(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    hid = await habits.create_habit(1, "Сон 7+", part_of_day=habits.MORNING)
    today = await habits.local_date_str(1)
    await habits.log_habit(1, hid, today, habits.STATUS_DONE)
    text, _kb = await notifications.format_evening_checkin(1)
    assert "не закрыто с утра" not in text
