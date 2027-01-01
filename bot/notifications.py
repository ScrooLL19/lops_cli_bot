"""Формирование текстов сообщений бота: брифинг, чек-ин, алерты, недельный отчёт."""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

from aiogram.types import InlineKeyboardMarkup

from core.database import get_db
from core.timeutil import get_tz, local_now
from modules import finance, habits, nutrition
from bot import keyboards


async def _user_row(user_id: int):
    return await get_db().fetchone("SELECT * FROM users WHERE user_id = ?", (user_id,))


async def _today_spending(user_id: int, tz_name: str) -> int:
    now = local_now(tz_name)
    tz = get_tz(tz_name)
    start_local = datetime.combine(now.date(), time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    start_utc = start_local.astimezone(timezone.utc).isoformat()
    end_utc = end_local.astimezone(timezone.utc).isoformat()
    row = await get_db().fetchone(
        """
        SELECT COALESCE(SUM(amount), 0) AS total FROM transactions
        WHERE user_id = ? AND is_deleted = 0 AND type = 'expense'
          AND created_at >= ? AND created_at < ?
        """,
        (user_id, start_utc, end_utc),
    )
    return int(row["total"] or 0) if row else 0


async def format_morning_briefing(
    user_id: int,
) -> tuple[str, InlineKeyboardMarkup | None]:
    """Утренний брифинг: план привычек + дневной лимит + ближайшие списания.

    Возвращает ``(текст, клавиатура)``; клавиатура — интерактивные кнопки для
    утренних привычек (``morning`` и ``anytime``), чтобы отметить их сразу.
    """
    user = await _user_row(user_id)
    tz_name = user["timezone"] if user else "UTC"
    finance_on = bool(user["finance_enabled"]) if user else True
    today = local_now(tz_name).date().isoformat()

    checklist = await habits.today_checklist(user_id)
    budget = await finance.daily_budget(user_id) if finance_on else None
    recurring = await finance.upcoming_recurring(user_id, days=3) if finance_on else []

    lines = ["☀️ <b>Доброе утро! План на день</b>", ""]
    if checklist:
        lines.append("✅ <b>Привычки:</b>")
        for item in checklist:
            log = item.get("log")
            done = habits.is_completed(item, log)
            if done:
                mark = "✅"
            elif item["habit_type"] == habits.COUNTER and int((log or {}).get("value") or 0) > 0:
                mark = "◐"
            else:
                mark = "○"
            progress = ""
            if item["habit_type"] == habits.COUNTER:
                value = int((log or {}).get("value") or 0)
                progress = f" {value}/{int(item['target_value'] or 1)}"
            streak = f" 🔥{item['streak']}" if item.get("streak") else ""
            lines.append(f"{mark} {item['icon']} {item['title']}{progress}{streak}")
    else:
        lines.append("— Привычек на сегодня нет.")
    lines.append("")

    if finance_on:
        lines.append("💰 <b>Бюджет:</b>")
        lines.append(f"• Лимит на день: <b>{finance.format_money(budget['per_day'])}</b>")
        lines.append(
            f"• Потрачено за месяц: {finance.format_money(budget['spent'])} из "
            f"{finance.format_money(budget['budget'])} ({budget['percent']}%)"
        )
        lines.append("")

        if recurring:
            lines.append("📅 <b>Ближайшие платежи:</b>")
            for item in recurring:
                when = "сегодня" if item["days_left"] == 0 else f"через {item['days_left']} дн."
                lines.append(
                    f"• {item['title']} — {finance.format_money(int(item['amount']))} ({when})"
                )

    morning_pending = [
        item
        for item in checklist
        if habits.matches_part_of_day(item, habits.MORNING)
        and not habits.is_completed(item, item.get("log"))
        and not (
            item.get("log")
            and item["log"]["status"] in (habits.STATUS_SKIPPED, habits.STATUS_POSTPONED)
        )
    ]
    if morning_pending:
        lines.append("")
        lines.append("🌅 <b>Утренние привычки:</b>")

    return "\n".join(lines).strip(), keyboards.checkin_keyboard(
        morning_pending, today, "mor"
    )


async def format_evening_checkin(
    user_id: int,
) -> tuple[str, InlineKeyboardMarkup | None]:
    """Вечерний чек-ин: живой чек-лист привычек за день + итоги трат.

    Возвращает ``(текст, клавиатура)``. Текст — список всех привычек на сегодня
    со статусами (``✅`` выполнено, ``◐`` частично, ``⏭`` пропущено, ``•`` не
    отмечено); клавиатура — единая, по одному блоку на незакрытую привычку
    (кнопка-привычка + действия). Перерисовывается после каждой отметки.
    """
    user = await _user_row(user_id)
    tz_name = user["timezone"] if user else "UTC"
    finance_on = bool(user["finance_enabled"]) if user else True
    today = local_now(tz_name).date().isoformat()

    checklist = await habits.today_checklist(user_id)
    spent = await _today_spending(user_id, tz_name) if finance_on else 0

    lines = ["🌙 <b>Вечерний чек-ин</b>", ""]
    pending: list[dict] = []
    morning_left = 0
    if checklist:
        for item in checklist:
            log = item.get("log") or {}
            is_counter = item["habit_type"] == habits.COUNTER
            value = int(log.get("value") or 0)
            target = int(item.get("target_value") or 1)
            done = habits.is_completed(item, item.get("log"))
            skipped = log.get("status") in (habits.STATUS_SKIPPED, habits.STATUS_POSTPONED)
            if done:
                mark = "✅"
            elif skipped:
                mark = "⏭"
            elif is_counter and value > 0:
                mark = "◐"
            else:
                mark = "•"
            progress = f" {value}/{target}" if is_counter else ""
            # Незакрытые пункты, запланированные на утро, помечаем 🌅 — вечером
            # видно «хвост» с утра (см. matches_part_of_day: вечер показывает всё).
            from_morning = (
                (item.get("part_of_day") or habits.ANYTIME) == habits.MORNING
                and not done
                and not skipped
            )
            prefix = "🌅 " if from_morning else ""
            lines.append(f"{prefix}{mark} {item['icon']} {item['title']}{progress}")
            if not done and not skipped:
                pending.append(item)
                if from_morning:
                    morning_left += 1
    else:
        lines.append("— Привычек на сегодня нет.")
    lines.append("")
    if pending:
        lines.append(f"Осталось закрыть: <b>{len(pending)}</b>")
        if morning_left:
            lines.append(f"🌅 Из них не закрыто с утра: <b>{morning_left}</b>")
    else:
        lines.append("🎉 Все привычки на сегодня закрыты!")
    lines.append("")
    if finance_on:
        lines.append(f"💸 Потрачено за сегодня: <b>{finance.format_money(spent)}</b>")

    return "\n".join(lines), keyboards.checkin_keyboard(pending, today, "chk")


def format_limit_alert(alert: dict, threshold: int) -> str:
    """Сообщение при достижении лимита категории (80% или 100%)."""
    icon = "⚠️" if threshold == 80 else "🚨"
    if threshold >= 100:
        return (
            f"{icon} <b>Лимит превышен!</b>\n"
            f"{alert['icon']} {alert['name']}: потрачено "
            f"{finance.format_money(alert['spent'])} из {finance.format_money(alert['limit'])} "
            f"({alert['percent']}%)."
        )
    return (
        f"{icon} <b>Лимит почти исчерпан</b>\n"
        f"{alert['icon']} {alert['name']}: {alert['percent']}% "
        f"({finance.format_money(alert['spent'])} из {finance.format_money(alert['limit'])})."
    )


async def budget_alerts(user_id: int) -> list[dict]:
    """Пороги 80/100 по общему месячному бюджету и лимитам категорий.

    Возвращает список алертов с уникальным ключом (для идемпотентности).
    """
    alerts: list[dict] = []

    budget = await finance.daily_budget(user_id)
    if budget.get("budget"):
        for threshold in (80, 100):
            if budget["percent"] >= threshold:
                alerts.append(
                    {
                        "key": f"budget:{threshold}",
                        "threshold": threshold,
                        "name": "Месячный бюджет",
                        "icon": "💰",
                        "spent": budget["spent"],
                        "limit": budget["budget"],
                        "percent": budget["percent"],
                    }
                )

    for item in await finance.check_limits(user_id):
        for threshold in (80, 100):
            if item["percent"] >= threshold:
                alerts.append(
                    {
                        "key": f"limit:{item['category_id']}:{threshold}",
                        "threshold": threshold,
                        "name": item["name"],
                        "icon": item["icon"],
                        "spent": item["spent"],
                        "limit": item["limit"],
                        "percent": item["percent"],
                    }
                )
    return alerts


async def dispatch_alerts(user_id: int, period: str, send) -> None:
    """Отправить новые (не отправленные ранее за period) алерты по бюджету/лимитам.

    `send` — async-функция отправки текста. Идемпотентность через notification_log.
    """
    for alert in await budget_alerts(user_id):
        if await get_db().mark_notified(user_id, alert["key"], period):
            await send(format_limit_alert(alert, alert["threshold"]))


async def format_weekly_report(user_id: int) -> str:
    """Еженедельный отчёт по привычкам (вечер воскресенья)."""
    user = await _user_row(user_id)
    tz_name = user["timezone"] if user else "UTC"
    now = local_now(tz_name)
    month = f"{now.year:04d}-{now.month:02d}"

    habits_list = await habits.get_habits(user_id)
    lines = ["📊 <b>Итоги недели по привычкам</b>", ""]
    if not habits_list:
        lines.append("Привычек пока нет — самое время добавить первую!")
        return "\n".join(lines)

    for habit in habits_list:
        data = await habits.heatmap(user_id, habit["id"], month)
        streak = await habits.compute_streak(user_id, habit)
        lines.append(
            f"{habit['icon']} <b>{habit['title']}</b>: "
            f"{data['done']}/{data['scheduled']} ({data['percent']}%), 🔥{streak}"
        )
    return "\n".join(lines)


async def format_nutrition_weekly(user_id: int) -> str:
    """Недельная сводка по калориям (пустая строка, если данных нет)."""
    days = await nutrition.weekly_summary(user_id, 7)
    if not any(int(d["calories"]) for d in days):
        return ""
    targets = await nutrition.get_targets(user_id)
    target_cal = float(targets.get("calories") or 0)
    lines = ["🍽 <b>Питание за неделю</b>"]
    total = 0
    for d in days:
        cal = int(d["calories"])
        total += cal
        lines.append(f"• {d['date'][5:]}: 🔥 {cal} ккал")
    avg = round(total / len(days)) if days else 0
    tail = f" (норма {round(target_cal)})" if target_cal else ""
    lines.append("")
    lines.append(f"Среднее: <b>{avg}</b> ккал/день{tail}")
    return "\n".join(lines)
