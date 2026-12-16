"""Интеграционные тесты привычек с временной БД.

Регрессия P0: `increment_habit` без явной даты падал с
``ProgrammingError: Error binding parameter 2: type 'coroutine' is not supported``
из-за пропущенного ``await`` у ``local_date_str`` (кнопка «➕ Шаг» в вебапп).
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from core import database
from core.database import Database
from core.timeutil import local_date
from modules import habits


@pytest.fixture
async def db(tmp_path: Path):
    """Временная БД вместо синглтона: подменяем core.database._db."""
    test_db = Database(tmp_path / "lops_test.db")
    await test_db.connect()
    await test_db.init()
    database._db = test_db
    try:
        yield test_db
    finally:
        await test_db.close()
        database._db = None


async def _make_counter(user_id: int = 1, target: int = 3) -> int:
    await database.get_db().ensure_user(user_id, "tester", timezone_name="UTC")
    return await habits.create_habit(
        user_id,
        "Вода",
        icon="💧",
        habit_type=habits.COUNTER,
        target_value=target,
        step_value=1,
        unit="стакана",
        schedule_type=habits.DAILY,
        schedule_value=[0, 1, 2, 3, 4, 5, 6],
        remind_times=["08:00"],
    )


async def test_increment_habit_without_date_uses_local_date(db) -> None:
    """Без log_date берётся локальная дата пользователя (а не корутина)."""
    habit_id = await _make_counter()
    log = await habits.increment_habit(1, habit_id, step=1)
    assert log["value"] == 1
    assert log["log_date"]


async def test_increment_habit_accumulates_to_target(db) -> None:
    habit_id = await _make_counter(target=3)
    await habits.increment_habit(1, habit_id, step=1, log_date="2024-01-01")
    await habits.increment_habit(1, habit_id, step=1, log_date="2024-01-01")
    log = await habits.increment_habit(1, habit_id, step=1, log_date="2024-01-01")
    assert log["value"] == 3
    assert log["status"] == habits.STATUS_DONE


async def test_increment_habit_uses_default_step_value(db) -> None:
    await database.get_db().ensure_user(2, "tester", timezone_name="UTC")
    habit_id = await habits.create_habit(
        2,
        "Чтение",
        icon="📚",
        habit_type=habits.COUNTER,
        target_value=30,
        step_value=5,
        unit="мин",
        schedule_type=habits.DAILY,
        schedule_value=[0, 1, 2, 3, 4, 5, 6],
    )
    log = await habits.increment_habit(2, habit_id, log_date="2024-01-01")
    assert log["value"] == 5


async def test_increment_missing_habit_raises(db) -> None:
    await database.get_db().ensure_user(3, "tester", timezone_name="UTC")
    with pytest.raises(ValueError):
        await habits.increment_habit(3, 9999, step=1, log_date="2024-01-01")


async def test_counter_increment_below_target_is_progress(db) -> None:
    habit_id = await _make_counter(target=3)
    log = await habits.increment_habit(1, habit_id, step=1)
    assert log["value"] == 1
    assert log["status"] == habits.STATUS_PROGRESS


async def test_counter_reaching_target_is_done(db) -> None:
    habit_id = await _make_counter(target=2)
    await habits.increment_habit(1, habit_id, step=1)
    log = await habits.increment_habit(1, habit_id, step=1)
    assert log["value"] == 2
    assert log["status"] == habits.STATUS_DONE


async def test_is_completed_counter_uses_value_vs_target(db) -> None:
    habit_id = await _make_counter(target=3)
    habit = await habits.get_habit(1, habit_id)
    assert habits.is_completed(habit, None) is False
    assert habits.is_completed(habit, {"status": habits.STATUS_PROGRESS, "value": 2}) is False
    assert habits.is_completed(habit, {"status": habits.STATUS_PROGRESS, "value": 3}) is True


async def test_log_done_completes_counter_to_target(db) -> None:
    habit_id = await _make_counter(target=4)
    log = await habits.log_habit(1, habit_id, "2024-01-01", habits.STATUS_DONE)
    assert int(log["value"]) == 4
    assert log["status"] == habits.STATUS_DONE


async def test_create_habit_stores_part_of_day(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    habit_id = await habits.create_habit(1, "Сон 7+", habit_type="boolean", part_of_day="morning")
    habit = await habits.get_habit(1, habit_id)
    assert habit["part_of_day"] == "morning"


async def test_create_habit_defaults_anytime(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    habit_id = await habits.create_habit(1, "Чтение")
    habit = await habits.get_habit(1, habit_id)
    assert habit["part_of_day"] == "anytime"


async def test_create_habit_normalizes_unknown_part_of_day(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    habit_id = await habits.create_habit(1, "Тест", part_of_day="bogus")
    habit = await habits.get_habit(1, habit_id)
    assert habit["part_of_day"] == "anytime"


async def test_clear_log_removes_mark(db) -> None:
    """Снятие отметки удаляет лог за дату (кнопка-переключатель)."""
    habit_id = await _make_counter(target=2)
    await habits.increment_habit(1, habit_id, step=2, log_date="2024-01-01")
    assert await habits.get_log(habit_id, "2024-01-01") is not None
    await habits.clear_log(1, habit_id, "2024-01-01")
    assert await habits.get_log(habit_id, "2024-01-01") is None


async def test_clear_log_missing_habit_raises(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    with pytest.raises(ValueError):
        await habits.clear_log(1, 9999, "2024-01-01")


async def _make_avoid(user_id: int = 1, created_days_ago: int = 0) -> int:
    await database.get_db().ensure_user(user_id, "tester", timezone_name="UTC")
    habit_id = await habits.create_habit(user_id, "Без сахара", habit_type=habits.AVOID)
    created = (local_date("UTC") - timedelta(days=created_days_ago)).isoformat()
    await database.get_db().execute(
        "UPDATE habits SET created_at = ? WHERE id = ?", (created, habit_id)
    )
    return habit_id


async def test_create_habit_sets_created_at(db) -> None:
    habit_id = await _make_avoid()
    habit = await habits.get_habit(1, habit_id)
    assert habit["created_at"]


async def test_avoid_new_habit_streak_is_zero(db) -> None:
    """Новая негативная привычка (создана сегодня) — серия 0, а не 1825."""
    habit_id = await _make_avoid(created_days_ago=0)
    habit = await habits.get_habit(1, habit_id)
    assert await habits.compute_streak(1, habit) == 0


async def test_avoid_streak_counts_clean_days_since_creation(db) -> None:
    habit_id = await _make_avoid(created_days_ago=10)
    habit = await habits.get_habit(1, habit_id)
    assert await habits.compute_streak(1, habit) == 10


async def test_avoid_streak_resets_on_relapse(db) -> None:
    habit_id = await _make_avoid(created_days_ago=10)
    relapse_day = (local_date("UTC") - timedelta(days=3)).isoformat()
    await habits.log_habit(1, habit_id, relapse_day, habits.STATUS_RELAPSE)
    habit = await habits.get_habit(1, habit_id)
    # Чистые дни: вчера и позавчера (срыв был 3 дня назад) → 2.
    assert await habits.compute_streak(1, habit) == 2


async def test_avoid_streak_zero_on_today_relapse(db) -> None:
    habit_id = await _make_avoid(created_days_ago=10)
    await habits.log_habit(1, habit_id, local_date("UTC").isoformat(), habits.STATUS_RELAPSE)
    habit = await habits.get_habit(1, habit_id)
    assert await habits.compute_streak(1, habit) == 0


async def test_avoid_today_done_counts(db) -> None:
    """Отметка «продержался сегодня» (done) засчитывается в серию."""
    habit_id = await _make_avoid(created_days_ago=0)
    await habits.log_habit(1, habit_id, local_date("UTC").isoformat(), habits.STATUS_DONE)
    habit = await habits.get_habit(1, habit_id)
    assert await habits.compute_streak(1, habit) == 1


async def test_avoid_today_done_adds_to_clean_days(db) -> None:
    habit_id = await _make_avoid(created_days_ago=10)
    await habits.log_habit(1, habit_id, local_date("UTC").isoformat(), habits.STATUS_DONE)
    habit = await habits.get_habit(1, habit_id)
    # 10 чистых дней до сегодня + сегодняшняя отметка.
    assert await habits.compute_streak(1, habit) == 11


async def test_counter_default_step_is_one(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    habit_id = await habits.create_habit(
        1, "Тренировка", habit_type=habits.COUNTER, target_value=60, unit="мин"
    )
    habit = await habits.get_habit(1, habit_id)
    # Шаг по умолчанию = 1 (например «стаканы» воды); минуты задаются явно.
    assert int(habit["step_value"]) == 1
