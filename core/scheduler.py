"""Планировщик APScheduler: минутный tick, брифинги, напоминания, алерты и бэкап БД."""

from __future__ import annotations

from datetime import datetime, timezone

from aiogram import Bot
from aiogram.types import BufferedInputFile
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from core import error_reporter
from core.config import get_settings
from core.database import get_db
from core.logging import get_logger
from core.timeutil import in_quiet_hours, local_now
from modules import finance, habits
from bot import keyboards, notifications

logger = get_logger(__name__)
settings = get_settings()


async def _safe_send(bot: Bot, chat_id: int, text: str, reply_markup=None) -> None:
    try:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось отправить сообщение %s: %s", chat_id, exc)


async def _send_morning(bot: Bot, user_id: int, period: str, finance_on: bool = True) -> None:
    db = get_db()
    if not await db.mark_notified(user_id, "morning", period):
        return
    text, keyboard = await notifications.format_morning_briefing(user_id)
    await _safe_send(bot, user_id, text, keyboard)

    # Алерты по бюджету и лимитам категорий утром (идемпотентно)
    month = period[:7]

    async def _send(text: str) -> None:
        await _safe_send(bot, user_id, text)

    if finance_on:
        await notifications.dispatch_alerts(user_id, month, _send)


async def _send_evening(bot: Bot, user_id: int, period: str) -> None:
    if not await get_db().mark_notified(user_id, "evening", period):
        return
    text, keyboard = await notifications.format_evening_checkin(user_id)
    await _safe_send(bot, user_id, text, keyboard)


async def _send_habit_reminders(bot: Bot, user_id: int, local_dt: datetime) -> None:
    period = local_dt.date().isoformat()
    for habit in await habits.habits_due_now(user_id, local_dt):
        key = f"habit:{habit['id']}"
        if not await get_db().mark_notified(user_id, key, f"{period} {local_dt.strftime('%H:%M')}"):
            continue
        # Прогресс счётчика прямо в тексте — видно контекст до нажатия.
        progress = ""
        if habit["habit_type"] == habits.COUNTER:
            log = await habits.get_log(habit["id"], period)
            value = int(log["value"]) if log else 0
            progress = f" ({value}/{int(habit['target_value'] or 1)})"
        text = f"🔔 Напоминание: {habit['icon']} <b>{habit['title']}</b>{progress}"
        kb = keyboards.habit_actions(
            habit["id"], period, habit["habit_type"] == habits.COUNTER, habit["kind"]
        )
        await _safe_send(bot, user_id, text, kb)


async def _send_recurring_reminders(bot: Bot, user_id: int) -> None:
    month = local_now((await _user_tz(user_id))).strftime("%Y-%m")
    for item in await finance.upcoming_recurring(user_id, days=3):
        key = f"recurring:{item['id']}"
        if not await get_db().mark_notified(user_id, key, month):
            continue
        when = "сегодня" if item["days_left"] == 0 else f"через {item['days_left']} дн."
        text = (
            f"📅 Напоминание о платеже: <b>{item['title']}</b>\n"
            f"{finance.format_money(int(item['amount']))} — {when}"
        )
        await _safe_send(bot, user_id, text, keyboards.recurring_actions(item["id"]))


async def _user_tz(user_id: int) -> str:
    row = await get_db().fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    return row["timezone"] if row else "UTC"


async def _send_weekly_report(bot: Bot, user_id: int, period: str) -> None:
    if not await get_db().mark_notified(user_id, "weekly", period):
        return
    await _safe_send(bot, user_id, await notifications.format_weekly_report(user_id))
    nutrition_text = await notifications.format_nutrition_weekly(user_id)
    if nutrition_text:
        await _safe_send(bot, user_id, nutrition_text)


async def _check_budget_alerts(bot: Bot, user_id: int, local_dt: datetime) -> None:
    """Периодическая проверка бюджета/лимитов (лов. траты, добавленные не из чата)."""
    month = local_dt.strftime("%Y-%m")

    async def _send(text: str) -> None:
        await _safe_send(bot, user_id, text)

    await notifications.dispatch_alerts(user_id, month, _send)


async def _reconcile_spares(user_id: int, period: str) -> None:
    """Раз в день авто-замораживаем пропущенные дни за счёт запасных (auto_freeze)."""
    if not await get_db().mark_notified(user_id, "spare_reconcile", period):
        return
    for habit in await habits.get_habits(user_id, kinds=(habits.KIND_HABIT,)):
        if int(habit.get("auto_freeze") or 0):
            await habits.reconcile_spares(user_id, habit)


async def _backup(bot: Bot, period: str) -> None:
    """Ночной бэкап БД. В Telegram отправляется только при backup_to_telegram."""
    if not settings.backup_to_telegram:
        return
    admin_id = settings.admin_id
    if not admin_id:
        return
    if not await get_db().mark_notified(admin_id, "backup", period):
        return
    try:
        db_path = settings.db_path
        content = db_path.read_bytes()
        document = BufferedInputFile(content, filename=f"lops_backup_{period}.db")
        await bot.send_document(admin_id, document, caption="🗄 Ночной бэкап БД")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Ошибка бэкапа: %s", exc)


async def tick(bot: Bot) -> None:
    """Ежеминутная проверка всех задач планировщика."""
    users = await get_db().all_users()
    now_utc = datetime.now(timezone.utc)
    for user in users:
        user_id = int(user["user_id"])
        tz_name = user["timezone"] or settings.timezone
        finance_on = bool(user["finance_enabled"]) if "finance_enabled" in user.keys() else True
        local = local_now(tz_name)
        hhmm = local.strftime("%H:%M")
        period = local.date().isoformat()

        morning_time = user["morning_time"] or settings.morning_time
        evening_time = user["evening_time"] or settings.evening_time
        # Окно тишины — от вечернего чек-ина до утреннего (через полночь).
        quiet = in_quiet_hours(hhmm, evening_time, morning_time)
        try:
            await _reconcile_spares(user_id, period)
            if hhmm == morning_time:
                await _send_morning(bot, user_id, period, finance_on)
            if hhmm == evening_time:
                await _send_evening(bot, user_id, period)
                if local.weekday() == 6:  # воскресенье
                    await _send_weekly_report(bot, user_id, period)
            # В тихие часы не шлём напоминания/алерты (брифинг и чек-ин — на границах окна).
            if not quiet:
                await _send_habit_reminders(bot, user_id, local)
                if finance_on:
                    await _send_recurring_reminders(bot, user_id)
                    await _check_budget_alerts(bot, user_id, local)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Ошибка tick для пользователя %s: %s", user_id, exc)
            await error_reporter.report_error("scheduler", exc)

    # Ночной бэкап (по UTC-времени сервера)
    if now_utc.strftime("%H:%M") == settings.backup_time:
        await _backup(bot, now_utc.date().isoformat())


def start_scheduler(bot: Bot) -> AsyncIOScheduler:
    """Запустить планировщик с минутным tick."""
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(tick, "interval", minutes=1, args=[bot], id="tick", replace_existing=True)
    scheduler.start()
    logger.info("Планировщик запущен (tick раз в минуту)")
    return scheduler
