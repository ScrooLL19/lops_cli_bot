"""Тесты расписания привычек."""

from __future__ import annotations

from datetime import date

from modules.habits import is_scheduled_on


def _habit(schedule_type: str, schedule_value) -> dict:
    return {"schedule_type": schedule_type, "schedule_value": schedule_value}


def test_daily_schedule_matches_weekday() -> None:
    # 2024-01-01 — понедельник (weekday == 0)
    habit = _habit("daily", [0, 2, 4])
    assert is_scheduled_on(habit, date(2024, 1, 1)) is True   # Пн
    assert is_scheduled_on(habit, date(2024, 1, 2)) is False  # Вт


def test_weekly_target_always_scheduled() -> None:
    habit = _habit("weekly_target", 3)
    assert is_scheduled_on(habit, date(2024, 1, 3)) is True
    assert is_scheduled_on(habit, date(2024, 1, 6)) is True
