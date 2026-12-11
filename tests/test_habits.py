"""Тесты расписания привычек."""

from __future__ import annotations

from datetime import date

from modules.habits import HABIT_TEMPLATES, is_on_pace, is_scheduled_on, matches_part_of_day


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


def test_monthly_schedule_matches_day() -> None:
    habit = _habit("monthly", 15)
    assert is_scheduled_on(habit, date(2024, 3, 15)) is True
    assert is_scheduled_on(habit, date(2024, 3, 14)) is False


def test_monthly_schedule_clamps_to_last_day() -> None:
    # 31-е число: в коротких месяцах — последний день месяца.
    habit = _habit("monthly", 31)
    assert is_scheduled_on(habit, date(2024, 1, 31)) is True
    assert is_scheduled_on(habit, date(2024, 2, 29)) is True   # високосный февраль
    assert is_scheduled_on(habit, date(2024, 4, 30)) is True
    assert is_scheduled_on(habit, date(2024, 2, 28)) is False  # не последний день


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


def _counter(target: int = 8, times: list[str] | None = None) -> dict:
    return {
        "habit_type": "counter",
        "target_value": target,
        "remind_times": times or ["09:00", "21:00"],
    }


def test_is_on_pace_counter_ahead_of_schedule() -> None:
    # Окно 09:00–21:00 (720 мин); в 15:00 прошло 360 → ожидается 8 * 360/720 = 4.
    habit = _counter(target=8, times=["09:00", "21:00"])
    assert is_on_pace(habit, 4, "15:00") is True   # ровно в темпе — не дёргаем
    assert is_on_pace(habit, 5, "15:00") is True   # опережает темп
    assert is_on_pace(habit, 3, "15:00") is False  # отстаёт — напомним


def test_is_on_pace_start_of_window_not_skipped() -> None:
    # В самом начале окна (elapsed = 0) напоминание не пропускается.
    habit = _counter(target=8, times=["09:00", "21:00"])
    assert is_on_pace(habit, 0, "09:00") is False
    assert is_on_pace(habit, 1, "09:00") is True  # уже что-то сделал — не дёргаем


def test_is_on_pace_not_applicable() -> None:
    # Не счётчик — адаптивность не применяется.
    boolean_habit = {"habit_type": "boolean", "target_value": 1, "remind_times": ["09:00", "15:00"]}
    assert is_on_pace(boolean_habit, 1, "15:00") is False
    # Одно напоминание — темпа нет.
    assert is_on_pace(_counter(times=["09:00"]), 5, "09:00") is False
    # Нулевая цель — пропускаем.
    assert is_on_pace(_counter(target=0, times=["09:00", "21:00"]), 0, "15:00") is False
