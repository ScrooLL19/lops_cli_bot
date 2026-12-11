"""Хелперы работы с таймзонами и границами периодов (UTC ↔ локальное время)."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo


def get_tz(tz_name: str) -> ZoneInfo:
    """Получить ZoneInfo по имени (fallback — UTC)."""
    try:
        return ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def local_now(tz_name: str) -> datetime:
    """Текущее время в таймзоне пользователя."""
    return datetime.now(get_tz(tz_name))


def local_date(tz_name: str, moment: datetime | None = None) -> date:
    """Локальная дата пользователя."""
    moment = moment or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(get_tz(tz_name)).date()


def local_date_str(tz_name: str, moment: datetime | None = None) -> str:
    """Локальная дата пользователя в формате YYYY-MM-DD."""
    return local_date(tz_name, moment).isoformat()


def parse_hhmm(value: str) -> time:
    """Разобрать 'HH:MM' в time (по умолчанию 00:00)."""
    try:
        hour, minute = value.strip().split(":")
        return time(int(hour), int(minute))
    except (ValueError, AttributeError):
        return time(0, 0)


def days_in_month(year: int, month: int) -> int:
    """Количество дней в месяце."""
    return monthrange(year, month)[1]


def month_bounds_utc(tz_name: str, year: int, month: int) -> tuple[str, str]:
    """Границы локального месяца [start, end) в UTC ISO-формате (для фильтра по created_at)."""
    tz = get_tz(tz_name)
    start_local = datetime(year, month, 1, tzinfo=tz)
    if month == 12:
        end_local = datetime(year + 1, 1, 1, tzinfo=tz)
    else:
        end_local = datetime(year, month + 1, 1, tzinfo=tz)
    return (
        start_local.astimezone(timezone.utc).isoformat(),
        end_local.astimezone(timezone.utc).isoformat(),
    )


def current_month_str(tz_name: str) -> str:
    """Текущий локальный месяц в формате YYYY-MM."""
    return local_now(tz_name).strftime("%Y-%m")


def parse_month(month: str | None, tz_name: str) -> tuple[int, int]:
    """Разобрать 'YYYY-MM' → (year, month); при ошибке — текущий локальный месяц."""
    if month:
        try:
            year_str, month_str = month.split("-")
            return int(year_str), int(month_str)
        except (ValueError, AttributeError):
            pass
    now = local_now(tz_name)
    return now.year, now.month


def in_quiet_hours(hhmm: str, evening: str, morning: str) -> bool:
    """Попадает ли локальное время ``HH:MM`` в окно тишины ``[evening, morning)``.

    Окно тихих часов — от вечернего времени чек-ина до утреннего (переход через
    полночь). Пример: ``evening='23:00'``, ``morning='10:00'`` → тишина 23:00–10:00.
    Если окно вырождено (``evening == morning``) или задано в «неверном» порядке
    (``evening < morning``), тихих часов нет. Сравнение строк корректно для
    формата ``HH:MM`` с ведущими нулями.
    """
    if not evening or not morning or evening == morning:
        return False
    if evening < morning:
        return False
    return hhmm >= evening or hhmm < morning
