"""Тесты расписания привычек."""

from __future__ import annotations

from datetime import date

from modules.habits import HABIT_TEMPLATES, is_scheduled_on, matches_part_of_day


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


def test_habit_templates_are_valid() -> None:
    assert len(HABIT_TEMPLATES) >= 5
    for template in HABIT_TEMPLATES:
        assert template["title"]
        assert template["habit_type"] in ("boolean", "counter", "avoid")
        assert template["schedule_type"] in ("daily", "weekly_target")
        if "schedule_value" in template:
            assert isinstance(template["schedule_value"], list)
            assert all(0 <= day <= 6 for day in template["schedule_value"])
        if template["habit_type"] == "counter":
            assert template.get("target_value", 0) > 0


def test_matches_part_of_day() -> None:
    morning = {"part_of_day": "morning"}
    evening = {"part_of_day": "evening"}
    anytime = {"part_of_day": "anytime"}
    missing = {}
    # Утром — только morning и anytime.
    assert matches_part_of_day(morning, "morning") is True
    assert matches_part_of_day(anytime, "morning") is True
    assert matches_part_of_day(missing, "morning") is True  # дефолт anytime
    assert matches_part_of_day(evening, "morning") is False
    # Вечером — всё (включая незакрытые утренние).
    assert matches_part_of_day(evening, "evening") is True
    assert matches_part_of_day(morning, "evening") is True
