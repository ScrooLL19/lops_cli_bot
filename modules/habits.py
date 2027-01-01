"""Доменный модуль привычек LOPS.

Типы boolean/counter/avoid, гибкие расписания (daily/weekly_target), логи,
серии (streaks), заморозка (freeze), минимальная версия, календарь, heatmap.
"""

from __future__ import annotations

import calendar
import json
from datetime import date, datetime, timedelta

from core.database import get_db, utcnow_iso
from core.logging import get_logger
from core.timeutil import get_tz, local_date, local_now

logger = get_logger(__name__)

BOOLEAN = "boolean"
COUNTER = "counter"
AVOID = "avoid"

DAILY = "daily"
WEEKLY_TARGET = "weekly_target"
MONTHLY = "monthly"
ONCE = "once"

# Тип записи: привычка (с аналитикой), периодическая задача (повтор без статистики),
# разовая задача (одна дата без статистики).
KIND_HABIT = "habit"
KIND_RECURRING_TASK = "recurring_task"
KIND_TASK = "task"
KINDS = (KIND_HABIT, KIND_RECURRING_TASK, KIND_TASK)

# Запасные дни: за каждые SPARE_EVERY активных дней — один запасной (макс. SPARE_MAX),
# который автоматически сохраняет серию при пропуске (при включённом auto_freeze).
SPARE_EVERY = 7
SPARE_MAX = 3

# К какой части суток относится привычка (для брифинга/чек-ина).
MORNING = "morning"
EVENING = "evening"
ANYTIME = "anytime"
PART_OF_DAY = (MORNING, EVENING, ANYTIME)

STATUS_DONE = "done"
STATUS_PROGRESS = "progress"
STATUS_SKIPPED = "skipped"
STATUS_FROZEN = "frozen"
STATUS_RELAPSE = "relapse"
STATUS_POSTPONED = "postponed"  # задача перенесена «на завтра»

HABIT_FIELDS = {
    "title",
    "icon",
    "kind",
    "auto_freeze",
    "habit_type",
    "target_value",
    "step_value",
    "min_value",
    "unit",
    "schedule_type",
    "schedule_value",
    "remind_times",
    "part_of_day",
    "is_archived",
    "postponed_to",
}

# Готовые шаблоны привычек для быстрого старта.
# schedule_value для daily — список дней недели (Пн=0 … Вс=6).
HABIT_TEMPLATES: list[dict] = [
    {"title": "Пить воду", "icon": "💧", "habit_type": COUNTER, "target_value": 8,
     "step_value": 1, "unit": "стаканов", "schedule_type": DAILY},
    {"title": "Зарядка", "icon": "🤸", "habit_type": BOOLEAN, "schedule_type": DAILY},
    {"title": "Медитация", "icon": "🧘", "habit_type": COUNTER, "target_value": 10,
     "step_value": 1, "unit": "мин", "schedule_type": DAILY},
    {"title": "Чтение", "icon": "📚", "habit_type": COUNTER, "target_value": 30,
     "step_value": 5, "unit": "мин", "schedule_type": DAILY},
    {"title": "Шаги", "icon": "🚶", "habit_type": COUNTER, "target_value": 8000,
     "step_value": 1000, "unit": "шагов", "schedule_type": DAILY},
    {"title": "Спорт", "icon": "🏋️", "habit_type": BOOLEAN, "schedule_type": DAILY,
     "schedule_value": [0, 2, 4]},
    {"title": "Без сахара", "icon": "🚫", "habit_type": AVOID, "schedule_type": DAILY},
    {"title": "Английский", "icon": "🇬🇧", "habit_type": COUNTER, "target_value": 15,
     "step_value": 5, "unit": "мин", "schedule_type": DAILY},
    {"title": "Дневник", "icon": "📝", "habit_type": BOOLEAN, "schedule_type": DAILY},
    {"title": "Сон 7+ часов", "icon": "😴", "habit_type": BOOLEAN, "schedule_type": DAILY},
]


async def _user_tz(user_id: int) -> str:
    row = await get_db().fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    return row["timezone"] if row else "UTC"


def _decode_habit(row) -> dict:
    habit = dict(row)
    habit["schedule_value"] = json.loads(habit["schedule_value"] or "[]")
    habit["remind_times"] = json.loads(habit["remind_times"] or "[]")
    if not habit.get("kind"):
        habit["kind"] = KIND_HABIT
    return habit


# --------------------------- CRUD ---------------------------


async def get_habits(
    user_id: int, include_archived: bool = False, kinds: tuple[str, ...] | None = None
) -> list[dict]:
    sql = "SELECT * FROM habits WHERE user_id = ?"
    params: list = [user_id]
    if not include_archived:
        sql += " AND is_archived = 0"
    if kinds:
        sql += f" AND kind IN ({', '.join('?' for _ in kinds)})"
        params.extend(kinds)
    sql += " ORDER BY id"
    rows = await get_db().fetchall(sql, params)
    return [_decode_habit(row) for row in rows]


async def get_habit(user_id: int, habit_id: int) -> dict | None:
    row = await get_db().fetchone(
        "SELECT * FROM habits WHERE id = ? AND user_id = ?", (habit_id, user_id)
    )
    return _decode_habit(row) if row else None


async def create_habit(
    user_id: int,
    title: str,
    icon: str = "",
    habit_type: str = BOOLEAN,
    target_value: int = 1,
    step_value: int = 1,
    min_value: int = 0,
    unit: str = "",
    schedule_type: str = DAILY,
    schedule_value: list | int | str | None = None,
    remind_times: list[str] | None = None,
    part_of_day: str = ANYTIME,
    kind: str = KIND_HABIT,
) -> int:
    kind = kind if kind in KINDS else KIND_HABIT
    if kind == KIND_TASK:
        schedule_type = ONCE
    elif kind == KIND_RECURRING_TASK and schedule_type == ONCE:
        schedule_type = DAILY
    if kind != KIND_HABIT:
        # У задач нет счётчиков и негативного типа — только простая отметка.
        habit_type = BOOLEAN
        target_value = 1
        unit = ""
    if schedule_value is None:
        if schedule_type == ONCE:
            schedule_value = local_date(await _user_tz(user_id)).isoformat()
        elif schedule_type == DAILY:
            schedule_value = list(range(7))
        elif schedule_type == MONTHLY:
            schedule_value = 1
        else:
            schedule_value = 3
    if part_of_day not in PART_OF_DAY:
        part_of_day = ANYTIME
    return await get_db().execute_returning_id(
        """
        INSERT INTO habits (user_id, title, icon, kind, habit_type, target_value, step_value,
                            min_value, unit, schedule_type, schedule_value, remind_times,
                            part_of_day, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            title,
            icon,
            kind,
            habit_type,
            target_value,
            step_value,
            min_value,
            unit,
            schedule_type,
            json.dumps(schedule_value),
            json.dumps(remind_times or []),
            part_of_day,
            utcnow_iso(),
        ),
    )


async def update_habit(user_id: int, habit_id: int, **fields) -> None:
    data = {k: v for k, v in fields.items() if k in HABIT_FIELDS}
    if not data:
        return
    if "schedule_value" in data:
        data["schedule_value"] = json.dumps(data["schedule_value"])
    if "remind_times" in data:
        data["remind_times"] = json.dumps(data["remind_times"])
    assignments = ", ".join(f"{key} = ?" for key in data)
    params = list(data.values()) + [habit_id, user_id]
    await get_db().execute(f"UPDATE habits SET {assignments} WHERE id = ? AND user_id = ?", params)


async def archive_habit(user_id: int, habit_id: int) -> None:
    await update_habit(user_id, habit_id, is_archived=1)


# --------------------------- Расписание ---------------------------


def is_scheduled_on(habit: dict, day: date) -> bool:
    """Запланирована ли запись на конкретный день."""
    schedule_type = habit["schedule_type"]
    if schedule_type == ONCE:
        return str(habit["schedule_value"]) == day.isoformat()
    if schedule_type == DAILY:
        return day.weekday() in habit["schedule_value"]
    if schedule_type == MONTHLY:
        # День месяца; если такого числа нет (напр. 31-е) — последний день месяца.
        want = int(habit["schedule_value"] or 1)
        last = calendar.monthrange(day.year, day.month)[1]
        return day.day == min(want, last)
    return True  # weekly_target — любой день


async def _count_done(habit_id: int, start: date, end: date) -> int:
    row = await get_db().fetchone(
        """
        SELECT COUNT(*) AS cnt FROM habit_logs
        WHERE habit_id = ? AND status IN ('done', 'frozen') AND log_date >= ? AND log_date <= ?
        """,
        (habit_id, start.isoformat(), end.isoformat()),
    )
    return int(row["cnt"] or 0) if row else 0


async def habits_for_date(user_id: int, target: date) -> list[dict]:
    """Записи (привычки и задачи), запланированные на дату (с учётом weekly_target).

    Перенесённые задачи (``postponed_to``): показываем в день переноса (даже если
    он вне расписания) и скрываем в день, с которого перенесли; просроченный
    перенос снимаем лениво.
    """
    habits = await get_habits(user_id)
    iso = target.isoformat()
    next_iso = (target + timedelta(days=1)).isoformat()
    result = []
    for habit in habits:
        postponed = str(habit.get("postponed_to") or "")
        if postponed:
            if postponed < iso:
                await update_habit(user_id, habit["id"], postponed_to="")
                postponed = ""
            elif postponed == iso:
                result.append(habit)
                continue
            elif postponed == next_iso:
                continue  # это день, с которого экземпляр перенесён на завтра
        if habit["schedule_type"] == WEEKLY_TARGET:
            week_start = target - timedelta(days=target.weekday())
            done = await _count_done(habit["id"], week_start, week_start + timedelta(days=6))
            if done < int(habit["schedule_value"] or 1):
                result.append(habit)
        elif is_scheduled_on(habit, target):
            result.append(habit)
    return result


async def postpone_task(user_id: int, habit_id: int, log_date: str) -> str:
    """Перенести задачу «на завтра» — то же время напоминания (``remind_times``).

    Разовая задача сдвигает свою дату (``schedule_value``), периодическая получает
    разовое исключение ``postponed_to`` — общее расписание не меняется. За дату
    переноса ставится лог ``postponed``: глушит повторные напоминания в этот день
    и защищает от двойного нажатия. Возвращает ISO-дату нового срока.
    """
    habit = await get_habit(user_id, habit_id)
    if habit is None:
        raise ValueError("Задача не найдена")
    if habit.get("kind", KIND_HABIT) == KIND_HABIT:
        raise ValueError("Перенос доступен только для задач")
    existing = await get_log(habit_id, log_date)
    if existing and existing["status"] == STATUS_POSTPONED:
        # Уже переносили с этой даты — повторный клик не сдвигает ещё на день.
        if habit["schedule_type"] == ONCE:
            return str(habit["schedule_value"])
        return str(habit.get("postponed_to") or "")
    try:
        base = date.fromisoformat(log_date)
    except ValueError as exc:
        raise ValueError("Некорректная дата переноса") from exc
    if habit["schedule_type"] == ONCE:
        # Смещаем от фактической даты задачи (клик по «вчерашнему» напоминанию).
        try:
            base = max(base, date.fromisoformat(str(habit["schedule_value"])))
        except (ValueError, TypeError):
            pass
    target_iso = (base + timedelta(days=1)).isoformat()
    if habit["schedule_type"] == ONCE:
        await update_habit(user_id, habit_id, schedule_value=target_iso)
    else:
        await update_habit(user_id, habit_id, postponed_to=target_iso)
    await log_habit(user_id, habit_id, log_date, STATUS_POSTPONED)
    return target_iso


# --------------------------- Логи ---------------------------


async def get_log(habit_id: int, log_date: str) -> dict | None:
    row = await get_db().fetchone(
        "SELECT * FROM habit_logs WHERE habit_id = ? AND log_date = ?", (habit_id, log_date)
    )
    return dict(row) if row else None


async def log_habit(
    user_id: int,
    habit_id: int,
    log_date: str,
    status: str,
    value: int | None = None,
    note: str = "",
    auto: int = 0,
) -> dict:
    """Создать/обновить лог привычки (upsert по UNIQUE(habit_id, log_date))."""
    db = get_db()
    habit = await get_habit(user_id, habit_id)
    if habit is None:
        raise ValueError("Привычка не найдена")

    existing = await get_log(habit_id, log_date)
    if value is None:
        value = int(existing["value"]) if existing else 0
    # Для счётчика «выполнено» доводит значение до цели (кнопка «✓» = завершить).
    if habit["habit_type"] == COUNTER and status == STATUS_DONE:
        value = max(value, int(habit["target_value"] or 1))

    if existing:
        await db.execute(
            "UPDATE habit_logs SET value = ?, status = ?, note = ?, auto = ? WHERE habit_id = ? AND log_date = ?",
            (value, status, note or existing["note"], auto, habit_id, log_date),
        )
    else:
        await db.execute(
            "INSERT INTO habit_logs (habit_id, user_id, log_date, value, status, note, auto) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (habit_id, user_id, log_date, value, status, note, auto),
        )
    assert (updated := await get_log(habit_id, log_date)) is not None
    # Отметка в день переноса закрывает перенесённый экземпляр — снимаем исключение.
    if status in (STATUS_DONE, STATUS_SKIPPED) and str(habit.get("postponed_to") or "") == log_date:
        await update_habit(user_id, habit_id, postponed_to="")
    return updated


async def clear_log(user_id: int, habit_id: int, log_date: str) -> None:
    """Снять отметку привычки за дату (удалить лог).

    Используется кнопкой-переключателем и действием «Снять отметку»: позволяет
    отменить случайную отметку «выполнено» или обнулить значение счётчика.
    """
    habit = await get_habit(user_id, habit_id)
    if habit is None:
        raise ValueError("Привычка не найдена")
    await get_db().execute(
        "DELETE FROM habit_logs WHERE habit_id = ? AND log_date = ?", (habit_id, log_date)
    )


# --------------------------- Запасные дни ---------------------------


async def spare_status(user_id: int, habit: dict) -> dict:
    """Состояние запасных дней: заработано, доступно, прогресс до следующего.

    За каждые ``SPARE_EVERY`` выполненных дней — один запасной (до ``SPARE_MAX``).
    Израсходованные — авто-заморозки (``status='frozen'`` с ``auto=1``).
    """
    rows = await get_db().fetchall(
        "SELECT status, auto FROM habit_logs WHERE habit_id = ?", (habit["id"],)
    )
    active = sum(1 for r in rows if r["status"] == STATUS_DONE)
    used = sum(1 for r in rows if r["status"] == STATUS_FROZEN and int(r["auto"] or 0) == 1)
    earned = min(SPARE_MAX, active // SPARE_EVERY)
    available = max(0, earned - used)
    progress = active % SPARE_EVERY
    return {
        "active_days": active,
        "earned": earned,
        "used": used,
        "available": available,
        "max": SPARE_MAX,
        "every": SPARE_EVERY,
        "progress": progress,
        "to_next": SPARE_EVERY - progress,
        "at_max": earned >= SPARE_MAX,
        "auto_freeze": int(habit.get("auto_freeze") or 0),
    }


async def reconcile_spares(user_id: int, habit: dict, days_back: int = SPARE_EVERY) -> int:
    """Авто-заморозка пропущенных запланированных дней за счёт запасных.

    Только для привычек с включённым ``auto_freeze``: для каждого пропущенного дня
    (без лога) в пределах последних ``days_back`` суток списывается запасной и
    ставится лог ``frozen`` с флагом ``auto=1`` (серия сохраняется). Возвращает
    число замороженных дней.
    """
    if habit.get("kind", KIND_HABIT) != KIND_HABIT or not int(habit.get("auto_freeze") or 0):
        return 0
    if habit.get("schedule_type") != DAILY:
        return 0
    tz_name = await _user_tz(user_id)
    today = local_date(tz_name)
    available = (await spare_status(user_id, habit))["available"]
    if available <= 0:
        return 0
    frozen = 0
    for offset in range(days_back, 0, -1):
        if frozen >= available:
            break
        day = today - timedelta(days=offset)
        if not is_scheduled_on(habit, day):
            continue
        if await get_log(habit["id"], day.isoformat()):
            continue
        await log_habit(user_id, habit["id"], day.isoformat(), STATUS_FROZEN, auto=1)
        frozen += 1
    return frozen


def is_completed(habit: dict, log: dict | None) -> bool:
    """Выполнена ли привычка в этот день (для счётчика — ``value ≥ target``)."""
    if not log:
        return False
    if habit["habit_type"] == COUNTER:
        return int(log.get("value") or 0) >= int(habit["target_value"] or 1)
    return log.get("status") in (STATUS_DONE, STATUS_FROZEN)


async def task_closure(user_id: int, item: dict) -> dict:
    """Состояние разовой задачи для «Архива»: выполнена или просрочена.

    ``is_done`` — есть лог за дату задачи со статусом ``done``/``skipped``;
    ``is_overdue`` — дата уже прошла, а отметки нет (``days_overdue`` — на сколько
    дней просрочено). Для привычек и периодических задач — пустое состояние.
    """
    if item.get("kind") != KIND_TASK:
        return {"is_done": False, "is_overdue": False, "days_overdue": 0}
    due = str(item.get("schedule_value") or "")
    log = await get_log(item["id"], due) if due else None
    is_done = bool(log and log.get("status") in (STATUS_DONE, STATUS_SKIPPED))
    is_overdue = False
    days_overdue = 0
    if not is_done and due:
        try:
            due_date = date.fromisoformat(due)
            days_overdue = max(0, (local_date(await _user_tz(user_id)) - due_date).days)
            is_overdue = days_overdue > 0
        except ValueError:
            pass
    return {"is_done": is_done, "is_overdue": is_overdue, "days_overdue": days_overdue}


async def increment_habit(
    user_id: int, habit_id: int, step: int | None = None, log_date: str | None = None
) -> dict:
    """Увеличить значение counter-привычки; ``done`` — только при достижении цели."""
    habit = await get_habit(user_id, habit_id)
    if habit is None:
        raise ValueError("Привычка не найдена")
    log_date = log_date or await local_date_str(user_id)
    existing = await get_log(habit_id, log_date)
    current = int(existing["value"]) if existing else 0
    increment = step if step is not None else int(habit["step_value"] or 1)
    new_value = current + increment
    target = int(habit["target_value"] or 1)
    status = STATUS_DONE if new_value >= target else STATUS_PROGRESS
    return await log_habit(user_id, habit_id, log_date, status, value=new_value)


async def local_date_str(user_id: int) -> str:
    tz_name = await _user_tz(user_id)
    return local_date(tz_name).isoformat()


# --------------------------- Серии (streak) ---------------------------


def _habit_created_date(habit: dict, tz_name: str) -> date | None:
    """Локальная дата создания привычки (якорь серии). ``None``, если неизвестна."""
    raw = habit.get("created_at")
    if not raw:
        return None
    try:
        moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    return local_date(tz_name, moment)


async def compute_streak(user_id: int, habit: dict) -> int:
    """Подсчёт непрерывной серии (для счётчика — по достижению цели)."""
    if habit.get("kind", KIND_HABIT) != KIND_HABIT:
        return 0  # задачи не ведут статистику
    db = get_db()
    rows = await db.fetchall(
        "SELECT log_date, status, value FROM habit_logs WHERE habit_id = ?", (habit["id"],)
    )
    logs = {
        row["log_date"]: {"status": row["status"], "value": row["value"]} for row in rows
    }
    tz_name = await _user_tz(user_id)
    today = local_date(tz_name)

    if habit["habit_type"] == AVOID:
        # Серия — «чистые» дни с момента создания (или последнего срыва).
        # Сегодня засчитываем, если отмечено «продержался» (done/frozen); срыв — сброс.
        start = _habit_created_date(habit, tz_name)
        if start is None:
            return 0
        today_log = logs.get(today.isoformat())
        if today_log and today_log["status"] == STATUS_RELAPSE:
            return 0
        streak = 0
        if today_log and today_log["status"] in (STATUS_DONE, STATUS_FROZEN):
            streak += 1  # «продержался сегодня» засчитан
        day = today - timedelta(days=1)
        for _ in range(365 * 5):
            if day < start:
                break
            log = logs.get(day.isoformat())
            if log and log["status"] == STATUS_RELAPSE:
                break
            streak += 1
            day -= timedelta(days=1)
        return streak

    if habit["schedule_type"] == WEEKLY_TARGET:
        target = int(habit["schedule_value"] or 1)
        # Считаем выполненные дни по неделям из уже загруженных логов (без N+1 запросов).
        week_done: dict[date, int] = {}
        for day_str, log in logs.items():
            if not is_completed(habit, log):
                continue
            try:
                logged = date.fromisoformat(day_str)
            except ValueError:
                continue
            week_start = logged - timedelta(days=logged.weekday())
            week_done[week_start] = week_done.get(week_start, 0) + 1

        current_week = today - timedelta(days=today.weekday())
        streak = 0
        week_start = current_week
        for _ in range(260):
            if week_done.get(week_start, 0) >= target:
                streak += 1
            elif week_start < current_week:
                break  # прошлая неделя не закрыта — серия прервана
            # текущая неделя ещё не закрыта — не прерываем
            week_start -= timedelta(days=7)
        return streak

    streak = 0
    day = today
    if is_scheduled_on(habit, day) and not is_completed(habit, logs.get(day.isoformat())):
        day -= timedelta(days=1)  # сегодня ещё не отмечено — не разрываем серию
    for _ in range(365 * 2):
        if is_scheduled_on(habit, day):
            if is_completed(habit, logs.get(day.isoformat())):
                streak += 1
            else:
                break
        day -= timedelta(days=1)
    return streak


async def weekly_progress(user_id: int, habit: dict) -> tuple[int, int] | None:
    """Прогресс текущей недели для ``weekly_target``: (сделано, цель). Иначе ``None``.

    Считает выполненные дни с начала недели (Пн) по сегодня включительно.
    """
    if habit.get("kind", KIND_HABIT) != KIND_HABIT or habit["schedule_type"] != WEEKLY_TARGET:
        return None
    tz_name = await _user_tz(user_id)
    today = local_date(tz_name)
    week_start = today - timedelta(days=today.weekday())
    rows = await get_db().fetchall(
        """
        SELECT log_date, status, value FROM habit_logs
        WHERE habit_id = ? AND log_date >= ? AND log_date <= ?
        """,
        (habit["id"], week_start.isoformat(), today.isoformat()),
    )
    done = sum(
        1
        for row in rows
        if is_completed(habit, {"status": row["status"], "value": row["value"]})
    )
    return done, int(habit["schedule_value"] or 1)


# --------------------------- Календарь и heatmap ---------------------------


async def month_calendar(user_id: int, month: str | None = None) -> dict:
    """Календарь дисциплины за месяц по всем привычкам."""
    tz_name = await _user_tz(user_id)
    now = local_now(tz_name)
    if month:
        year, mon = (int(x) for x in month.split("-"))
    else:
        year, mon = now.year, now.month
    start = date(year, mon, 1)
    end = date(year + (mon == 12), (mon % 12) + 1, 1) - timedelta(days=1)

    habits = await get_habits(user_id, kinds=(KIND_HABIT,))
    result = []
    for habit in habits:
        rows = await get_db().fetchall(
            "SELECT log_date, status, value FROM habit_logs WHERE habit_id = ? AND log_date >= ? AND log_date <= ?",
            (habit["id"], start.isoformat(), end.isoformat()),
        )
        result.append(
            {
                "id": habit["id"],
                "title": habit["title"],
                "icon": habit["icon"],
                "habit_type": habit["habit_type"],
                "target_value": habit["target_value"],
                "schedule_type": habit["schedule_type"],
                "schedule_value": habit["schedule_value"],
                "logs": {
                    row["log_date"]: {"status": row["status"], "value": row["value"]}
                    for row in rows
                },
            }
        )
    return {"year": year, "month": mon, "days": end.day, "habits": result}


async def heatmap(user_id: int, habit_id: int, month: str | None = None) -> dict:
    """Heatmap и % выполнения по одной привычке за месяц."""
    habit = await get_habit(user_id, habit_id)
    if habit is None:
        raise ValueError("Привычка не найдена")
    tz_name = await _user_tz(user_id)
    now = local_now(tz_name)
    if month:
        year, mon = (int(x) for x in month.split("-"))
    else:
        year, mon = now.year, now.month
    start = date(year, mon, 1)
    end = date(year + (mon == 12), (mon % 12) + 1, 1) - timedelta(days=1)

    rows = await get_db().fetchall(
        "SELECT log_date, status, value FROM habit_logs WHERE habit_id = ? AND log_date >= ? AND log_date <= ?",
        (habit_id, start.isoformat(), end.isoformat()),
    )
    logs = {
        row["log_date"]: {"status": row["status"], "value": row["value"]} for row in rows
    }

    cells = []
    scheduled = 0
    done = 0
    day = start
    while day <= end:
        if habit["schedule_type"] == DAILY and day.weekday() not in habit["schedule_value"]:
            day += timedelta(days=1)
            continue
        if day > now.date():
            break
        scheduled += 1
        log = logs.get(day.isoformat())
        completed = is_completed(habit, log)
        if completed:
            done += 1
        cells.append(
            {
                "date": day.isoformat(),
                "status": (log or {}).get("status"),
                "value": (log or {}).get("value"),
                "done": completed,
            }
        )
        day += timedelta(days=1)

    return {
        "cells": cells,
        "scheduled": scheduled,
        "done": done,
        "percent": round(done / scheduled * 100) if scheduled else 0,
        "habit_type": habit["habit_type"],
        "target": int(habit["target_value"] or 1),
    }


async def checklist_for_date(user_id: int, target: date | None = None) -> list[dict]:
    """Чек-лист записей (привычки и задачи) на дату с логами и streak.

    ``target=None`` — сегодня. Streak считается только для привычек.
    """
    if target is None:
        target = local_date(await _user_tz(user_id))
    items = await habits_for_date(user_id, target)
    result = []
    for item in items:
        log = await get_log(item["id"], target.isoformat())
        streak = (
            await compute_streak(user_id, item)
            if item.get("kind", KIND_HABIT) == KIND_HABIT
            else 0
        )
        result.append({**item, "log": log, "streak": streak})
    return result


async def today_checklist(user_id: int) -> list[dict]:
    """Чек-лист записей на сегодня (обёртка над checklist_for_date)."""
    return await checklist_for_date(user_id)


def matches_part_of_day(item: dict, part: str) -> bool:
    """Подходит ли привычка для указанной части суток.

    ``morning`` → только ``morning`` и ``anytime`` (вечерние утром не спрашиваем);
    ``evening`` → всё (вечерний чек-ин показывает все незакрытые привычки,
    включая незакрытые утренние).
    """
    if part == MORNING:
        return (item.get("part_of_day") or ANYTIME) in (MORNING, ANYTIME)
    return True


async def checklist_for_part(user_id: int, part: str) -> list[dict]:
    """Чек-лист привычек на сегодня, отфильтрованный по части суток."""
    return [item for item in await today_checklist(user_id) if matches_part_of_day(item, part)]


def _hhmm_to_min(value: str) -> int | None:
    """Перевести 'HH:MM' в минуты от начала суток (None при неверном формате)."""
    try:
        hh, mm = str(value).split(":")
        return int(hh) * 60 + int(mm)
    except (ValueError, AttributeError):
        return None


def is_on_pace(habit: dict, value: int, now_hhmm: str) -> bool:
    """Идёт ли счётчик в графике к текущему моменту (адаптивные напоминания).

    Применимо только к счётчикам с несколькими напоминаниями в день: сравниваем
    текущий прогресс с ожидаемым (пропорционально прошедшей части окна). Если факт
    не отстаёт от темпа — очередное напоминание можно пропустить, чтобы не дёргать.

    Окно — от первого до последнего напоминания; ожидание = ``target * elapsed / total``.
    В самом начале окна (elapsed = 0) напоминание не пропускается.
    """
    if habit.get("habit_type") != COUNTER:
        return False
    times = habit.get("remind_times") or []
    if len(times) < 2:
        return False
    target = int(habit.get("target_value") or 0)
    if target <= 0:
        return False
    marks = [m for m in (_hhmm_to_min(t) for t in times) if m is not None]
    if len(marks) < 2:
        return False
    start, end = min(marks), max(marks)
    total = end - start
    if total <= 0:
        return False
    now = _hhmm_to_min(now_hhmm)
    if now is None:
        return False
    elapsed = max(0, min(now - start, total))
    expected = target * elapsed / total
    # Пропускаем, если не отстаём от темпа. В начале окна (expected = 0)
    # не дёргаем только при нулевом прогрессе; если уже что-то сделано — молчим.
    return value >= expected and (expected > 0 or value > 0)


async def habits_due_now(user_id: int, local_dt: datetime | None = None) -> list[dict]:
    """Привычки, для которых наступило время напоминания (с учётом темпа)."""
    tz_name = await _user_tz(user_id)
    local_dt = local_dt or local_now(tz_name)
    hhmm = local_dt.strftime("%H:%M")
    target = local_dt.date()

    result = []
    for habit in await habits_for_date(user_id, target):
        if hhmm not in habit["remind_times"]:
            continue
        log = await get_log(habit["id"], target.isoformat())
        if log and log["status"] in (STATUS_DONE, STATUS_FROZEN, STATUS_SKIPPED, STATUS_POSTPONED):
            continue
        value = int(log["value"]) if log else 0
        if habit["habit_type"] == COUNTER and value >= int(habit["target_value"]):
            continue
        # Адаптивно: не беспокоим, если счётчик идёт в графике.
        if is_on_pace(habit, value, hhmm):
            continue
        result.append(habit)
    return result


