"""Тесты окна тишины (тихие часы) в планировщике."""

from __future__ import annotations

from core.timeutil import in_quiet_hours


def test_quiet_window_crosses_midnight() -> None:
    # Вечер 23:00, утро 10:00 → тишина 23:00–10:00 (через полночь).
    evening, morning = "23:00", "10:00"
    assert in_quiet_hours("23:00", evening, morning) is True   # начало окна
    assert in_quiet_hours("23:01", evening, morning) is True
    assert in_quiet_hours("00:00", evening, morning) is True
    assert in_quiet_hours("03:30", evening, morning) is True
    assert in_quiet_hours("09:59", evening, morning) is True
    assert in_quiet_hours("10:00", evening, morning) is False  # конец окна (exclusive)
    assert in_quiet_hours("12:00", evening, morning) is False
    assert in_quiet_hours("22:59", evening, morning) is False


def test_quiet_window_empty_when_equal() -> None:
    assert in_quiet_hours("00:00", "10:00", "10:00") is False
    assert in_quiet_hours("10:00", "10:00", "10:00") is False


def test_quiet_window_empty_when_evening_before_morning() -> None:
    # Некорректный порядок — тихих часов нет.
    assert in_quiet_hours("21:30", "21:00", "22:00") is False
    assert in_quiet_hours("00:00", "08:00", "09:00") is False


def test_quiet_window_empty_on_missing_values() -> None:
    assert in_quiet_hours("03:00", "", "10:00") is False
    assert in_quiet_hours("03:00", "23:00", "") is False
