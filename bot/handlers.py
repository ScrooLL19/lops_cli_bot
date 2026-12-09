"""Обработчики Telegram-бота LOPS: команды, быстрый ввод трат, inline-кнопки, фото-чеки."""

from __future__ import annotations

import json

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from core.config import get_settings
from core.database import get_db
from core.logging import get_logger
from modules import finance, habits, media_stub
from bot import keyboards, notifications

logger = get_logger(__name__)
router = Router()
settings = get_settings()

HELP_TEXT = (
    "👋 <b>LOPS — пульт управления рутиной</b>\n\n"
    "Пишите мне операции одной строкой:\n"
    "• <code>350 кофе</code> — расход\n"
    "• <code>+50000 аванс</code> — доход\n"
    "• <code>1500.50 такси</code> — с копейками\n\n"
    "Команды:\n"
    "/today — сводка на сегодня\n"
    "/report — отчёт за месяц в Excel\n"
    "/help — эта справка\n\n"
    "Полный дашборд — в Mini App."
)


def _is_allowed(user_id: int, username: str | None) -> bool:
    return settings.is_user_allowed(user_id, username)


async def _ensure_user(message: Message) -> None:
    await get_db().ensure_user(message.from_user.id, message.from_user.username)


async def _maybe_alert_limits(user_id: int, message: Message) -> None:
    """Отправить алерты по лимитам 80/100 (идемпотентно)."""
    from core.timeutil import local_now

    user = await get_db().fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = user["timezone"] if user else "Asia/Krasnoyarsk"
    period = local_now(tz_name).strftime("%Y-%m")

    for alert in await finance.check_limits(user_id):
        for threshold in (80, 100):
            if alert["percent"] >= threshold:
                key = f"limit:{alert['category_id']}:{threshold}"
                if await get_db().mark_notified(user_id, key, period):
                    await message.answer(notifications.format_limit_alert(alert, threshold))


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        await message.answer("⛔ Доступ запрещён.")
        return
    await _ensure_user(message)
    await message.answer(
        HELP_TEXT,
        reply_markup=keyboards.dashboard_reply_keyboard(settings.webapp_url),
    )
    menu = keyboards.main_menu(settings.webapp_url)
    if menu:
        await message.answer("Открыть дашборд:", reply_markup=menu)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await message.answer(HELP_TEXT)


@router.message(Command("today"))
async def cmd_today(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    text = await notifications.format_morning_briefing(message.from_user.id)
    await message.answer(text)


@router.message(Command("report"))
async def cmd_report(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    from aiogram.types import BufferedInputFile

    content = await finance.build_month_xlsx(message.from_user.id)
    document = BufferedInputFile(content, filename="lops_report.xlsx")
    await message.answer_document(document, caption="📊 Отчёт за месяц")


@router.message(F.text & ~F.text.startswith("/"))
async def handle_text(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)

    parsed = finance.parse_transaction(message.text)
    if parsed is None:
        return  # не похоже на операцию — не спамим

    category_id = await finance.resolve_category(message.from_user.id, parsed.comment, parsed.type)
    tx_id = await finance.add_transaction(
        message.from_user.id, parsed.type, parsed.amount_cents, category_id, parsed.comment
    )
    category = await finance.get_category(message.from_user.id, category_id) if category_id else None

    sign = "➕ Доход" if parsed.type == finance.INCOME else "➖ Расход"
    category_label = f"{category['icon']} {category['name']}" if category else "—"
    text = (
        f"{sign}: <b>{finance.format_money(parsed.amount_cents)}</b>\n"
        f"Категория: {category_label}"
    )
    if parsed.comment:
        text += f"\nКомментарий: {parsed.comment}"

    await message.answer(text, reply_markup=keyboards.transaction_actions(tx_id))
    await _maybe_alert_limits(message.from_user.id, message)


@router.message(F.photo)
async def handle_photo(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)

    recognizer = media_stub.get_recognizer()
    if isinstance(recognizer, media_stub.NullRecognizer):
        await message.answer(
            "📷 Распознавание чеков пока отключено. Введите сумму вручную, например: "
            "<code>350 продукты</code>."
        )
        return

    photo = message.photo[-1]
    buffer = await message.bot.download(photo)
    result = await recognizer.recognize(buffer.getvalue() if buffer else b"")
    if not result.available:
        await message.answer(f"📷 Не удалось распознать чек: {result.error}")
        return

    amount_cents = int(round(result.total * 100))
    comment = "Чек"
    category_id = await finance.resolve_category(message.from_user.id, comment, finance.EXPENSE)
    receipt_json = json.dumps(
        {"total": result.total, "items": [i.__dict__ for i in result.items]}, ensure_ascii=False
    )
    tx_id = await finance.add_transaction(
        message.from_user.id, finance.EXPENSE, amount_cents, category_id, comment, receipt_json
    )
    await message.answer(
        f"🧾 Чек распознан: <b>{finance.format_money(amount_cents)}</b>\n"
        f"Позиций: {len(result.items)}",
        reply_markup=keyboards.transaction_actions(tx_id),
    )


# --------------------------- Callback-кнопки ---------------------------


@router.callback_query(F.data.startswith("tx:cancel:"))
async def on_tx_cancel(callback: CallbackQuery) -> None:
    tx_id = int(callback.data.split(":")[2])
    ok = await finance.soft_delete_transaction(callback.from_user.id, tx_id)
    await callback.answer("Запись отменена" if ok else "Не найдено")
    if ok and callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("habit:done:"))
async def on_habit_done(callback: CallbackQuery) -> None:
    _, _, habit_id, log_date = callback.data.split(":")
    habit = await habits.get_habit(callback.from_user.id, int(habit_id))
    value = int(habit["target_value"]) if habit and habit["habit_type"] == habits.COUNTER else None
    await habits.log_habit(
        callback.from_user.id, int(habit_id), log_date, habits.STATUS_DONE, value=value
    )
    await callback.answer("✅ Отмечено")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("habit:step:"))
async def on_habit_step(callback: CallbackQuery) -> None:
    _, _, habit_id, log_date = callback.data.split(":")
    log = await habits.increment_habit(callback.from_user.id, int(habit_id), log_date=log_date)
    habit = await habits.get_habit(callback.from_user.id, int(habit_id))
    unit = habit["unit"] if habit else ""
    await callback.answer(f"+{habit['step_value'] if habit else 1} {unit} → {log['value']}")


@router.callback_query(F.data.startswith("habit:snooze:"))
async def on_habit_snooze(callback: CallbackQuery) -> None:
    await callback.answer("⏰ Отложено на 30 минут", show_alert=False)


@router.callback_query(F.data.startswith("habit:skip:"))
async def on_habit_skip(callback: CallbackQuery) -> None:
    _, _, habit_id, log_date = callback.data.split(":")
    await habits.log_habit(
        callback.from_user.id, int(habit_id), log_date, habits.STATUS_SKIPPED
    )
    await callback.answer("⏭ Пропущено")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("rec:pay:"))
async def on_recurring_pay(callback: CallbackQuery) -> None:
    recurring_id = int(callback.data.split(":")[2])
    tx_id = await finance.mark_recurring_paid(callback.from_user.id, recurring_id)
    if tx_id:
        await callback.answer("✅ Платёж зафиксирован")
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
    else:
        await callback.answer("Платёж не найден")
