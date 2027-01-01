"""Обработчики Telegram-бота LOPS: команды, быстрый ввод трат, inline-кнопки, фото-чеки.

Плюс текстовый ввод воды/веса/еды (КБЖУ по справочнику) и долгов.
"""

from __future__ import annotations

import html
import json
import re
from datetime import timedelta, timezone

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardRemove,
)

from core import access
from core.config import get_settings
from core.database import get_db
from core.logging import get_logger
from core.timeutil import local_now
from modules import finance, habits, media_stub, nutrition
from bot import keyboards, notifications

logger = get_logger(__name__)
router = Router()

# Незавершённые операции, ждущие уточнения типа (ключ — user_id).
_pending: dict[int, dict] = {}


class TxEdit(StatesGroup):
    """FSM-состояния правки операций из чата."""

    waiting_amount = State()

def _help_text(finance_on: bool = True) -> str:
    """Текст /help; финансовые строки скрываются, если раздел отключён."""
    lines = [
        "👋 <b>LOPS — пульт управления рутиной</b>",
        "",
    ]
    if finance_on:
        lines += [
            "Пишите мне операции одной строкой:",
            "• <code>350 кофе</code> или <code>кофе 350</code> — расход",
            "• <code>+50000 аванс</code> или <code>зарплата 50000</code> — доход",
            "• <code>5к такси</code>, <code>1500.50</code> — «к/тыс» и копейки",
            "• <code>вчера 500 продукты</code> — запись на вчера",
            "",
            "📷 Пришлите фото чека или еды — распознаю и запишу автоматически.",
        ]
    else:
        lines.append("📷 Пришлите фото еды — распознаю и запишу автоматически.")
    lines += [
        "💧 Вода/вес текстом: <code>вода 250</code>, <code>вес 80</code>.",
        "🍽 Еда текстом: <code>еда 200 гречка</code> — КБЖУ по справочнику.",
    ]
    if finance_on:
        lines.append(
            "💳 Долг текстом: <code>долг Аня 500</code> (мне должны) / "
            "<code>я должен Аня 500</code>."
        )
    lines.append("")
    lines.append("Команды:")
    lines.append("/today — сводка на сегодня")
    if finance_on:
        lines.append("/balance — баланс за месяц")
        lines.append("/stats — статистика за месяц")
    lines.append("/food — КБЖУ за сегодня")
    lines.append("/water — вода за сегодня (/water 250 — добавить)")
    lines.append("/weight — вес (/weight 80 — записать)")
    if finance_on:
        lines.append("/debts — долги")
        lines.append("/report — отчёт за месяц в Excel")
    lines.append("/help — эта справка")
    lines.append("")
    lines.append("Полный дашборд — в Mini App.")
    return "\n".join(lines)


def _is_allowed(user_id: int, username: str | None) -> bool:
    return access.is_allowed(user_id, username)


async def _ensure_user(message: Message) -> None:
    await get_db().ensure_user(message.from_user.id, message.from_user.username)


async def _finance_on(user_id: int) -> bool:
    """Флаг финансового раздела у пользователя (по умолчанию включён)."""
    row = await get_db().fetchone(
        "SELECT finance_enabled FROM users WHERE user_id = ?", (user_id,)
    )
    return bool(row["finance_enabled"]) if row else True


FINANCE_OFF_TEXT = (
    "💰 Финансы отключены. Включите раздел в настройках Mini App «Настройки → Финансы»."
)


async def help_message(user_id: int):
    """Приветствие/справка с учётом флага финансов: ``(текст, клавиатура)``."""
    finance_on = await _finance_on(user_id)
    return _help_text(finance_on), keyboards.start_keyboard(finance_on)


async def _maybe_alert_limits(user_id: int, message: Message) -> None:
    """Отправить алерты 80/100 по бюджету и лимитам категорий (идемпотентно)."""
    from core.timeutil import local_now

    user = await get_db().fetchone(
        "SELECT timezone, finance_enabled FROM users WHERE user_id = ?", (user_id,)
    )
    if user is not None and not int(user["finance_enabled"] or 0):
        return
    tz_name = user["timezone"] if user else "UTC"
    period = local_now(tz_name).strftime("%Y-%m")

    async def _send(text: str) -> None:
        await message.answer(text)

    await notifications.dispatch_alerts(user_id, period, _send)


async def _templates_kb(user_id: int) -> InlineKeyboardMarkup | None:
    """Клавиатура быстрых трат из шаблонов (None, если шаблонов нет)."""
    return keyboards.templates_keyboard(await finance.get_templates(user_id))


async def _today_text(user_id: int) -> str:
    text, _ = await notifications.format_morning_briefing(user_id)
    return text


async def _balance_text(user_id: int) -> str:
    totals = await finance.month_totals(user_id)
    lines = [
        "💰 <b>Баланс за месяц</b>",
        f"Доход: <b>{finance.format_money(totals['income'])}</b>",
        f"Расход: <b>{finance.format_money(totals['expense'])}</b>",
        f"Баланс: <b>{finance.format_money(totals['balance'])}</b>",
    ]
    row = await get_db().fetchone(
        "SELECT monthly_budget FROM users WHERE user_id = ?", (user_id,)
    )
    if row and int(row["monthly_budget"] or 0) > 0:
        left = int(row["monthly_budget"]) - totals["expense"]
        lines.append(f"Остаток бюджета: <b>{finance.format_money(left)}</b>")
    return "\n".join(lines)


async def _stats_text(user_id: int) -> str:
    totals = await finance.month_totals(user_id)
    categories = await finance.spending_by_category(user_id)
    fc = await finance.forecast(user_id)
    lines = [
        "📊 <b>Статистика за месяц</b>",
        f"Расход: <b>{finance.format_money(totals['expense'])}</b> · "
        f"Доход: <b>{finance.format_money(totals['income'])}</b>",
    ]
    if categories:
        lines.append("")
        lines.append("<b>Топ категорий:</b>")
        for category in categories[:3]:
            lines.append(
                f"{html.escape(category['icon'])} {html.escape(category['name'])} — "
                f"{finance.format_money(category['amount'])} ({category['share']}%)"
            )
    lines.append("")
    lines.append(f"Прогноз до конца месяца: <b>{finance.format_money(fc['projected'])}</b>")
    if fc["budget"]:
        over = fc["projected"] > fc["budget"]
        lines.append(
            f"{'⚠️ Перерасход' if over else '✅ В бюджете'}: "
            f"{finance.format_money(abs(fc['delta']))}"
        )
    return "\n".join(lines)


async def _food_text(user_id: int) -> str:
    summary = await nutrition.day_summary(user_id)
    totals, targets = summary["totals"], summary["targets"]

    def part(value: float, target: float, unit: str) -> str:
        return f"{round(value)} / {round(target)} {unit}" if target else f"{round(value)} {unit}"

    lines = [
        "🍽 <b>КБЖУ за сегодня</b>",
        f"🔥 {part(totals['calories'], targets['calories'], 'ккал')}",
        f"🥩 Б {part(totals['protein'], targets['protein'], 'г')}",
        f"🧈 Ж {part(totals['fat'], targets['fat'], 'г')}",
        f"🍞 У {part(totals['carbs'], targets['carbs'], 'г')}",
    ]
    if summary["entries"]:
        lines.append(f"Записей: {len(summary['entries'])}")
    return "\n".join(lines)


async def _water_text(user_id: int) -> str:
    water = await nutrition.water_summary(user_id)
    return f"💧 Вода: <b>{water['total_ml']}</b> / {water['target_ml']} мл ({water['percent']}%)"


async def _debts_text(user_id: int) -> str:
    # Только открытые долги: закрытые (в т.ч. отмеченные в Mini App) не показываем.
    return _format_debts(await finance.get_debts(user_id, status="open"))


async def _send_report(message: Message, user_id: int) -> None:
    from aiogram.types import BufferedInputFile

    content = await finance.build_month_xlsx(user_id)
    document = BufferedInputFile(content, filename="lops_report.xlsx")
    await message.answer_document(document, caption="📊 Отчёт за месяц")


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        await access.record_request(message.from_user.id, message.from_user.username)
        await message.answer("⛔ Доступ ограничен.")
        return
    await _ensure_user(message)
    finance_on = await _finance_on(message.from_user.id)
    # Снимаем возможную «залипшую» reply-клавиатуру у существующих пользователей.
    await message.answer(_help_text(finance_on), reply_markup=ReplyKeyboardRemove())
    await message.answer("Разделы:", reply_markup=keyboards.start_keyboard(finance_on))
    if finance_on:
        templates_kb = await _templates_kb(message.from_user.id)
        if templates_kb is not None:
            await message.answer("⚡ Быстрые траты (одним тапом):", reply_markup=templates_kb)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    finance_on = await _finance_on(message.from_user.id)
    await message.answer(_help_text(finance_on), reply_markup=keyboards.start_keyboard(finance_on))


@router.message(Command("today"))
async def cmd_today(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    await message.answer(
        await _today_text(message.from_user.id),
        reply_markup=keyboards.today_keyboard(await _finance_on(message.from_user.id)),
    )


@router.message(Command("report"))
async def cmd_report(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    if not await _finance_on(message.from_user.id):
        await message.answer(FINANCE_OFF_TEXT)
        return
    await _send_report(message, message.from_user.id)


@router.message(Command("debts"))
async def cmd_debts(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    if not await _finance_on(message.from_user.id):
        await message.answer(FINANCE_OFF_TEXT)
        return
    await message.answer(
        await _debts_text(message.from_user.id), reply_markup=keyboards.debts_keyboard()
    )


@router.message(Command("balance"))
async def cmd_balance(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    if not await _finance_on(message.from_user.id):
        await message.answer(FINANCE_OFF_TEXT)
        return
    await message.answer(
        await _balance_text(message.from_user.id), reply_markup=keyboards.finance_keyboard()
    )
    templates_kb = await _templates_kb(message.from_user.id)
    if templates_kb is not None:
        await message.answer("⚡ Быстрые траты:", reply_markup=templates_kb)


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    if not await _finance_on(message.from_user.id):
        await message.answer(FINANCE_OFF_TEXT)
        return
    await message.answer(
        await _stats_text(message.from_user.id), reply_markup=keyboards.finance_keyboard()
    )


@router.message(Command("food"))
async def cmd_food(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    await message.answer(
        await _food_text(message.from_user.id), reply_markup=keyboards.nutrition_keyboard()
    )


@router.message(Command("water"))
async def cmd_water(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    user_id = message.from_user.id
    parts = (message.text or "").split(maxsplit=1)
    prefix = ""
    if len(parts) > 1 and parts[1].strip().isdigit():
        amount = int(parts[1].strip())
        if amount > 0:
            await nutrition.add_water(user_id, amount)
            prefix = f"💧 Добавлено {amount} мл\n"
    await message.answer(
        prefix + await _water_text(user_id), reply_markup=keyboards.nutrition_keyboard()
    )


@router.message(Command("weight"))
async def cmd_weight(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)
    parts = (message.text or "").split(maxsplit=1)
    value: float | None = None
    if len(parts) > 1:
        try:
            value = float(parts[1].strip().replace(",", "."))
        except ValueError:
            value = None
    if value and value > 0:
        await nutrition.set_weight(message.from_user.id, value)
        await message.answer(f"⚖️ Вес записан: <b>{value:g} кг</b>")
        return
    await message.answer("⚖️ Укажите вес, например <code>/weight 80</code>.")


# --------------------------- Dev: превью сообщений (только админ) ---------------------------

_PREVIEW_KINDS = ("morning", "evening", "reminder", "recurring", "weekly", "backup")


def _preview_menu_text() -> str:
    return "🛠 <b>Превью сообщений</b>\nВыберите тип:"


def _preview_keyboard_with_menu(kb: InlineKeyboardMarkup | None) -> InlineKeyboardMarkup:
    """Добавить к превью ряд «⬅️ Меню», чтобы вернуться к выбору типа."""
    rows = [list(row) for row in (kb.inline_keyboard if kb else [])]
    rows.append([InlineKeyboardButton(text="⬅️ Меню", callback_data="dev:menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _preview_content(
    kind: str, user_id: int
) -> tuple[str, InlineKeyboardMarkup | None]:
    """Собрать содержимое сообщения для dev-превью (боевые форматтеры, без отправки).

    Намеренно НЕ зовём ``_send_morning``/``_send_evening`` из планировщика: они
    выставляют ``mark_notified`` и подавили бы реальную отправку за сегодня.
    """
    if kind == "morning":
        return await notifications.format_morning_briefing(user_id)
    if kind == "evening":
        return await notifications.format_evening_checkin(user_id)
    if kind == "weekly":
        parts = [
            await notifications.format_weekly_report(user_id),
            await notifications.format_nutrition_weekly(user_id),
        ]
        return "\n\n".join(p for p in parts if p), None
    if kind == "reminder":
        habit = next(iter(await habits.get_habits(user_id)), None)
        if habit is None:
            return "🔔 Напоминание: (нет привычек для превью)", None
        log_date = await habits.local_date_str(user_id)
        text = f"🔔 Напоминание: {habit['icon']} <b>{habit['title']}</b>"
        kb = keyboards.habit_actions(
            habit["id"],
            log_date,
            habit["habit_type"] == habits.COUNTER,
            habit.get("kind", habits.KIND_HABIT),
        )
        return text, kb
    if kind == "recurring":
        items = await finance.upcoming_recurring(user_id, days=3)
        if not items:
            return "📅 Напоминание о платеже: (нет ближайших платежей)", None
        item = items[0]
        when = "сегодня" if item["days_left"] == 0 else f"через {item['days_left']} дн."
        text = (
            f"📅 Напоминание о платеже: <b>{item['title']}</b>\n"
            f"{finance.format_money(int(item['amount']))} — {when}"
        )
        return text, keyboards.recurring_actions(item["id"])
    # kind == "backup" — подпись файла (сам файл не шлём).
    return "🗄 Ночной бэкап БД", None


@router.message(Command("preview"))
async def cmd_preview(message: Message, command: CommandObject) -> None:
    """Dev-превью сообщений бота. Только админ, отправка только в свой чат."""
    if message.from_user.id != get_settings().admin_id:
        return
    await _ensure_user(message)
    kind = (command.args or "").strip().lower()
    if kind in _PREVIEW_KINDS:
        text, kb = await _preview_content(kind, message.from_user.id)
        await message.answer(text, reply_markup=_preview_keyboard_with_menu(kb))
        return
    await message.answer(_preview_menu_text(), reply_markup=keyboards.preview_keyboard())


@router.callback_query(F.data.startswith("dev:"))
async def on_preview(callback: CallbackQuery) -> None:
    """Переключение типов dev-превью (только админ)."""
    if callback.from_user.id != get_settings().admin_id:
        await callback.answer("Нет доступа", show_alert=True)
        return
    kind = callback.data.split(":", 1)[1]
    await callback.answer()
    if callback.message is None:
        return
    if kind == "close":
        await callback.message.edit_reply_markup(reply_markup=None)
        return
    if kind == "menu":
        await callback.message.edit_text(
            _preview_menu_text(), reply_markup=keyboards.preview_keyboard()
        )
        return
    if kind not in _PREVIEW_KINDS:
        return
    text, kb = await _preview_content(kind, callback.from_user.id)
    try:
        await callback.message.edit_text(text, reply_markup=_preview_keyboard_with_menu(kb))
    except TelegramBadRequest:
        pass


def _format_debts(debts: list[dict]) -> str:
    if not debts:
        return "💳 Долгов нет."
    lines = ["💳 <b>Долги</b>", ""]
    for debt in debts:
        who = "мне должны" if debt["direction"] == finance.DEBT_OWED_TO_ME else "я должен"
        mark = "✅" if debt["status"] == "closed" else "•"
        line = (
            f"{mark} {html.escape(debt['counterparty'])} — "
            f"{finance.format_money(int(debt['amount']))} ({who})"
        )
        if debt.get("due_date"):
            line += f" · до {debt['due_date']}"
        lines.append(line)
    return "\n".join(lines)


async def _created_at_for_offset(user_id: int, day_offset: int) -> str | None:
    """UTC-метка операции для относительной даты (None — текущее время)."""
    if not day_offset:
        return None
    row = await get_db().fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "UTC"
    moment = local_now(tz_name) + timedelta(days=day_offset)
    return moment.astimezone(timezone.utc).isoformat()


async def _day_label(user_id: int, day_offset: int) -> str:
    """Локальная дата (дд.мм) операции со смещением."""
    row = await get_db().fetchone("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    tz_name = row["timezone"] if row else "UTC"
    return (local_now(tz_name) + timedelta(days=day_offset)).strftime("%d.%m")


async def _handle_nutrition_text(message: Message) -> bool:
    """Текстовый ввод воды/веса: «вода 250», «вес 80». True — обработано."""
    text = (message.text or "").strip()
    low = text.lower()
    is_water = bool(re.match(r"^вод[аыу]?\b", low))
    is_weight = bool(re.match(r"^вес\b", low))
    if not (is_water or is_weight):
        return False
    user_id = message.from_user.id
    num = re.search(r"\d+(?:[.,]\d+)?", text)
    if is_water:
        prefix = ""
        if num:
            amount = int(float(num.group().replace(",", ".")))
            await nutrition.add_water(user_id, amount)
            prefix = f"💧 Добавлено {amount} мл\n"
        await message.answer(
            prefix + await _water_text(user_id), reply_markup=keyboards.nutrition_keyboard()
        )
        return True
    if num:
        value = float(num.group().replace(",", "."))
        await nutrition.set_weight(user_id, value)
        await message.answer(f"⚖️ Вес записан: <b>{value:g} кг</b>")
    else:
        await message.answer("⚖️ Укажите вес, например <code>вес 80</code>.")
    return True


_FOOD_RE = re.compile(
    r"^(?:еда|съел[аи]?|поел[аи]?|покушала?)\s+(.+)$", re.IGNORECASE
)


def _parse_food_text(text: str) -> dict | None:
    """Разобрать «еда 200 гречка» / «еда гречка 200» → {weight, query} (вес по умолчанию 100 г)."""
    m = _FOOD_RE.match((text or "").strip())
    if not m:
        return None
    rest = m.group(1).strip()
    num = re.search(r"\d+(?:[.,]\d+)?", rest)
    weight = 100.0
    query = rest
    if num:
        weight = float(num.group().replace(",", "."))
        query = (rest[: num.start()] + " " + rest[num.end():]).strip()
    query = re.sub(r"\s+", " ", query).strip(" ,")
    if not query or weight <= 0:
        return None
    return {"weight": weight, "query": query}


_DEBT_I_OWE_PREFIXES = ("я должен", "должен", "занял", "взял в долг", "взяла в долг")
_DEBT_OWED_PREFIXES = ("мне должны", "долг", "одолжил", "дал в долг", "дала в долг")


def _parse_debt_text(text: str) -> dict | None:
    """Разобрать «долг Аня 500» / «я должен Аня 500» → {counterparty, amount_cents, direction}."""
    raw = (text or "").strip()
    low = raw.lower()
    direction: str | None = None
    rest = ""
    for prefix in _DEBT_I_OWE_PREFIXES:
        if low.startswith(prefix):
            direction = finance.DEBT_I_OWE
            rest = raw[len(prefix):]
            break
    if direction is None:
        for prefix in _DEBT_OWED_PREFIXES:
            if low.startswith(prefix):
                direction = finance.DEBT_OWED_TO_ME
                rest = raw[len(prefix):]
                break
    if direction is None:
        return None
    rest = rest.strip()
    num = re.search(r"\d[\d\s]*(?:[.,]\d+)?", rest)
    if not num:
        return None
    amount = float(num.group().replace(" ", "").replace(",", "."))
    if amount <= 0:
        return None
    counterparty = (rest[: num.start()] + " " + rest[num.end():]).strip()
    counterparty = re.sub(r"\s+", " ", counterparty).strip(" ,")
    counterparty = re.sub(r"^у\s+", "", counterparty, flags=re.IGNORECASE)
    return {
        "counterparty": counterparty or "Без имени",
        "amount_cents": int(round(amount * 100)),
        "direction": direction,
    }


async def _handle_food_text(message: Message) -> bool:
    """Текстовый ввод еды: «еда 200 гречка» — КБЖУ по справочнику продуктов. True — обработано."""
    parsed = _parse_food_text(message.text or "")
    if parsed is None:
        return False
    user_id = message.from_user.id
    products = await nutrition.list_products(user_id, parsed["query"])
    if not products:
        await message.answer(
            f"🍽 Не нашёл продукт «{html.escape(parsed['query'])}» в справочнике.\n"
            "Добавьте его в Mini App (Питание → Продукты) или укажите название точнее."
        )
        return True
    product = products[0]
    macros = nutrition.scale_macros(product, parsed["weight"])
    await nutrition.add_entry(
        user_id,
        product["name"],
        macros["calories"],
        macros["protein"],
        macros["fat"],
        macros["carbs"],
        weight=parsed["weight"],
    )
    await message.answer(
        f"🍽 <b>{html.escape(product['name'])}</b>, {parsed['weight']:g} г\n"
        f"{macros['calories']:g} ккал · Б {macros['protein']:g} · "
        f"Ж {macros['fat']:g} · У {macros['carbs']:g}"
    )
    return True


async def _handle_debt_text(message: Message) -> bool:
    """Текстовый ввод долга: «долг Аня 500», «я должен Аня 500». True — обработано."""
    parsed = _parse_debt_text(message.text or "")
    if parsed is None:
        return False
    await finance.create_debt(
        message.from_user.id,
        parsed["counterparty"],
        parsed["amount_cents"],
        parsed["direction"],
    )
    who = "я должен" if parsed["direction"] == finance.DEBT_I_OWE else "мне должны"
    await message.answer(
        f"💳 Долг записан: <b>{html.escape(parsed['counterparty'])}</b> — "
        f"{finance.format_money(parsed['amount_cents'])} ({who})."
    )
    return True


async def _build_tx_confirmation(user_id: int, tx_id: int) -> str:
    """Текст подтверждения операции (актуальное состояние из БД)."""
    tx = await finance.get_transaction(user_id, tx_id)
    if tx is None:
        return "Запись не найдена."
    category = (
        await finance.get_category(user_id, tx["category_id"]) if tx["category_id"] else None
    )
    sign = "➕ Доход" if tx["type"] == finance.INCOME else "➖ Расход"
    category_label = f"{category['icon']} {category['name']}" if category else "—"
    text = (
        f"{sign}: <b>{finance.format_money(int(tx['amount']))}</b>\n"
        f"Категория: {category_label}"
    )
    if tx["comment"]:
        text += f"\nКомментарий: {html.escape(tx['comment'])}"
    return text


async def _handle_new_transaction(message: Message, parsed: finance.ParsedTransaction) -> None:
    """Сохранить операцию или уточнить тип, если он неоднозначен."""
    user_id = message.from_user.id
    if not parsed.type_explicit:
        _pending[user_id] = {
            "amount_cents": parsed.amount_cents,
            "comment": parsed.comment,
            "day_offset": parsed.day_offset,
        }
        detail = f"\nКомментарий: {html.escape(parsed.comment)}" if parsed.comment else ""
        await message.answer(
            "🤔 Это трата или поступление?\n"
            f"Сумма: <b>{finance.format_money(parsed.amount_cents)}</b>{detail}",
            reply_markup=keyboards.type_choice_keyboard(),
        )
        return

    category_id = await finance.resolve_category(user_id, parsed.comment, parsed.type)
    created_at = await _created_at_for_offset(user_id, parsed.day_offset)
    tx_id = await finance.add_transaction(
        user_id,
        parsed.type,
        parsed.amount_cents,
        category_id,
        parsed.comment,
        created_at=created_at,
    )
    text = await _build_tx_confirmation(user_id, tx_id)
    if parsed.day_offset:
        text += f"\nДата: {await _day_label(user_id, parsed.day_offset)}"
    await message.answer(text, reply_markup=keyboards.transaction_actions(tx_id))
    await _maybe_alert_limits(user_id, message)


@router.message(TxEdit.waiting_amount, F.text, ~F.text.startswith("/"))
async def on_tx_amount_input(message: Message, state: FSMContext) -> None:
    """Ввод новой суммы для операции (правка из чата)."""
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    data = await state.get_data()
    tx_id = data.get("tx_id")
    parsed = finance.parse_transaction(message.text)
    if parsed is None:
        await message.answer("🤔 Не понял сумму. Введите число, например <code>350.50</code>.")
        return
    # Если пришла полноценная операция с комментарием — трактуем как новую запись.
    if parsed.comment.strip():
        await state.clear()
        await _handle_new_transaction(message, parsed)
        return
    await state.clear()
    if not tx_id:
        return
    await finance.update_transaction(message.from_user.id, tx_id, amount=parsed.amount_cents)
    await message.answer(
        await _build_tx_confirmation(message.from_user.id, tx_id),
        reply_markup=keyboards.transaction_actions(tx_id),
    )


@router.message(F.text & ~F.text.startswith("/"))
async def handle_text(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)

    if await _handle_nutrition_text(message):
        return
    if await _handle_food_text(message):
        return

    finance_on = await _finance_on(message.from_user.id)
    if not finance_on:
        return

    if await _handle_debt_text(message):
        return

    parsed = finance.parse_transaction(message.text)
    if parsed is None:
        # Не похоже на операцию: подсказываем формат только если есть цифры
        # (иначе это обычная реплика/приветствие — не спамим).
        if any(ch.isdigit() for ch in (message.text or "")):
            await message.answer(
                "🤔 Не понял сумму.\n"
                "Формат: <code>350 кофе</code> или <code>кофе 350</code>; "
                "для дохода — <code>+50000 аванс</code> или <code>зарплата 50000</code>."
            )
        return

    await _handle_new_transaction(message, parsed)


async def _handle_receipt(message: Message, receipt: media_stub.ReceiptResult) -> None:
    amount_cents = int(round(receipt.total * 100))
    comment = "Чек"
    # Категорию определяем по позициям чека (ключевые слова/история), затем fallback.
    cat_text = " ".join(item.name for item in receipt.items) or comment
    category_id = await finance.resolve_category(message.from_user.id, cat_text, finance.EXPENSE)
    receipt_json = json.dumps(
        {"total": receipt.total, "items": [i.__dict__ for i in receipt.items]},
        ensure_ascii=False,
    )
    tx_id = await finance.add_transaction(
        message.from_user.id, finance.EXPENSE, amount_cents, category_id, comment, receipt_json
    )
    lines = [f"🧾 Чек распознан: <b>{finance.format_money(amount_cents)}</b>"]
    if receipt.items:
        lines.append(f"Позиций: {len(receipt.items)}")
        for item in receipt.items[:10]:
            price = finance.format_money(int(round(item.price * 100)))
            lines.append(f"• {html.escape(item.name)} — {price}")
        if len(receipt.items) > 10:
            lines.append(f"…и ещё {len(receipt.items) - 10}")
    await message.answer("\n".join(lines), reply_markup=keyboards.transaction_actions(tx_id))
    await _maybe_alert_limits(message.from_user.id, message)


async def _handle_food(message: Message, food: media_stub.FoodResult) -> None:
    name = food.dish or "Приём пищи"
    entry_id = await nutrition.add_entry(
        message.from_user.id,
        name,
        food.calories,
        food.protein,
        food.fat,
        food.carbs,
        weight=food.weight,
    )
    summary = await nutrition.day_summary(message.from_user.id)
    totals = summary["totals"]
    macros = (
        f"🔥 {food.calories:.0f} ккал · Б {food.protein:.0f} · "
        f"Ж {food.fat:.0f} · У {food.carbs:.0f}"
    )
    details: list[str] = []
    if food.weight:
        details.append(f"{food.weight:.0f} г")
    if food.cooking_method:
        details.append(html.escape(food.cooking_method))
    if food.dressing and food.dressing.lower() not in ("нет", "без заправки", "-"):
        details.append(f"заправка: {html.escape(food.dressing)}")
    if details:
        macros += " · " + " · ".join(details)
    text = (
        f"🍽 <b>{html.escape(name)}</b>\n"
        f"{macros}\n\n"
        f"За сегодня: <b>{totals['calories']:.0f} ккал</b> "
        f"(Б {totals['protein']:.0f} / Ж {totals['fat']:.0f} / У {totals['carbs']:.0f})"
    )
    await message.answer(text, reply_markup=keyboards.nutrition_actions(entry_id))


@router.message(F.photo)
async def handle_photo(message: Message) -> None:
    if not _is_allowed(message.from_user.id, message.from_user.username):
        return
    await _ensure_user(message)

    recognizer = media_stub.get_recognizer()
    if isinstance(recognizer, media_stub.NullRecognizer):
        await message.answer(
            "📷 Распознавание по фото пока отключено. Введите сумму вручную, например: "
            "<code>350 продукты</code>."
        )
        return

    photo = message.photo[-1]
    buffer = await message.bot.download(photo)
    result = await recognizer.recognize(buffer.getvalue() if buffer else b"")
    if not result.available:
        await message.answer(f"📷 Не удалось распознать: {result.error}")
        return

    if result.kind == "food" and result.food is not None:
        await _handle_food(message, result.food)
        return
    if result.receipt is not None:
        if not await _finance_on(message.from_user.id):
            await message.answer(
                "📷 Чеки не записываю: раздел «Финансы» отключён в настройках Mini App."
            )
            return
        await _handle_receipt(message, result.receipt)
        return
    await message.answer("📷 Не удалось распознать изображение.")


# --------------------------- Callback-кнопки ---------------------------


@router.callback_query(F.data.startswith("nav:"))
async def on_nav(callback: CallbackQuery) -> None:
    if not _is_allowed(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await get_db().ensure_user(callback.from_user.id, callback.from_user.username)
    target = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    await callback.answer()
    if callback.message is None:
        return
    # Каждый раздел показывает свои, «нужные» кнопки (без повтора всего меню).
    builders: dict[str, tuple] = {
        "today": (_today_text, keyboards.today_keyboard),
        "balance": (_balance_text, keyboards.finance_keyboard),
        "stats": (_stats_text, keyboards.finance_keyboard),
        "food": (_food_text, keyboards.nutrition_keyboard),
        "water": (_water_text, keyboards.nutrition_keyboard),
        "debts": (_debts_text, keyboards.debts_keyboard),
    }
    entry = builders.get(target)
    if entry is None:
        return
    if target in ("balance", "stats", "debts") and not await _finance_on(user_id):
        await callback.message.answer(FINANCE_OFF_TEXT)
        return
    if target == "today":
        await callback.message.answer(
            await _today_text(user_id),
            reply_markup=keyboards.today_keyboard(await _finance_on(user_id)),
        )
        return
    builder, kb_factory = entry
    await callback.message.answer(await builder(user_id), reply_markup=kb_factory())


@router.callback_query(F.data.startswith("tpl:"))
async def on_template_add(callback: CallbackQuery) -> None:
    """Быстрая трата из шаблона: создаём операцию одним тапом."""
    if not _is_allowed(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    user_id = callback.from_user.id
    await get_db().ensure_user(user_id, callback.from_user.username)
    template_id = int(callback.data.split(":", 1)[1])
    templates = await finance.get_templates(user_id)
    template = next((t for t in templates if int(t["id"]) == template_id), None)
    if template is None:
        await callback.answer("Шаблон не найден")
        return
    amount = int(template["amount"])
    tx_id = await finance.add_transaction(
        user_id, finance.EXPENSE, amount, template["category_id"], template["title"] or ""
    )
    await callback.answer(f"➕ {template['title']}")
    if callback.message is not None:
        icon = html.escape(template.get("icon") or "")
        title = html.escape(template["title"] or "")
        await callback.message.answer(
            f"➖ Расход: <b>{finance.format_money(amount)}</b>\nШаблон: {icon} {title}".strip(),
            reply_markup=keyboards.transaction_actions(tx_id),
        )
        await _maybe_alert_limits(user_id, callback.message)


@router.callback_query(F.data.startswith("tx:cancel:"))
async def on_tx_cancel(callback: CallbackQuery) -> None:
    tx_id = int(callback.data.split(":")[2])
    ok = await finance.soft_delete_transaction(callback.from_user.id, tx_id)
    await callback.answer("Запись отменена" if ok else "Не найдено")
    if ok and callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("flow:type:"))
async def on_flow_type(callback: CallbackQuery) -> None:
    """Выбор типа для неоднозначной операции: сохраняем её."""
    if not _is_allowed(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    user_id = callback.from_user.id
    tx_type = callback.data.split(":")[2]
    if tx_type not in (finance.EXPENSE, finance.INCOME):
        await callback.answer("Не понял тип")
        return
    pending = _pending.pop(user_id, None)
    if pending is None:
        await callback.answer("Устарело — введите операцию заново")
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
        return
    await get_db().ensure_user(user_id, callback.from_user.username)
    category_id = await finance.resolve_category(user_id, pending["comment"], tx_type)
    day_offset = pending.get("day_offset", 0)
    created_at = await _created_at_for_offset(user_id, day_offset)
    tx_id = await finance.add_transaction(
        user_id,
        tx_type,
        pending["amount_cents"],
        category_id,
        pending["comment"],
        created_at=created_at,
    )
    await callback.answer("Записано")
    if callback.message:
        text = await _build_tx_confirmation(user_id, tx_id)
        if day_offset:
            text += f"\nДата: {await _day_label(user_id, day_offset)}"
        await callback.message.edit_text(
            text,
            reply_markup=keyboards.transaction_actions(tx_id),
        )
        await _maybe_alert_limits(user_id, callback.message)


@router.callback_query(F.data == "flow:cancel")
async def on_flow_cancel(callback: CallbackQuery) -> None:
    _pending.pop(callback.from_user.id, None)
    await callback.answer("Отменено")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(F.data.startswith("tx:type:"))
async def on_tx_type(callback: CallbackQuery) -> None:
    """Переключить тип операции (доход/расход) с переоценкой категории."""
    if not _is_allowed(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    user_id = callback.from_user.id
    tx_id = int(callback.data.split(":")[2])
    tx = await finance.get_transaction(user_id, tx_id)
    if tx is None:
        await callback.answer("Не найдено")
        return
    new_type = finance.INCOME if tx["type"] == finance.EXPENSE else finance.EXPENSE
    category_id = await finance.resolve_category(user_id, tx["comment"] or "", new_type)
    await finance.update_transaction(user_id, tx_id, type=new_type, category_id=category_id)
    await callback.answer("Тип изменён")
    if callback.message:
        await callback.message.edit_text(
            await _build_tx_confirmation(user_id, tx_id),
            reply_markup=keyboards.transaction_actions(tx_id),
        )
        await _maybe_alert_limits(user_id, callback.message)


@router.callback_query(F.data.startswith("tx:cat:"))
async def on_tx_category(callback: CallbackQuery) -> None:
    """Показать выбор категории для операции."""
    if not _is_allowed(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    user_id = callback.from_user.id
    tx_id = int(callback.data.split(":")[2])
    tx = await finance.get_transaction(user_id, tx_id)
    if tx is None:
        await callback.answer("Не найдено")
        return
    categories = await finance.get_categories(user_id, type=tx["type"])
    await callback.answer()
    if callback.message:
        await callback.message.edit_reply_markup(
            reply_markup=keyboards.category_picker_keyboard(tx_id, categories)
        )


@router.callback_query(F.data.startswith("tx:set:"))
async def on_tx_set_category(callback: CallbackQuery) -> None:
    """Установить выбранную категорию операции."""
    if not _is_allowed(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    user_id = callback.from_user.id
    _, _, tx_id_s, cat_id_s = callback.data.split(":")
    tx_id, cat_id = int(tx_id_s), int(cat_id_s)
    if await finance.get_transaction(user_id, tx_id) is None:
        await callback.answer("Не найдено")
        return
    await finance.update_transaction(user_id, tx_id, category_id=cat_id)
    await callback.answer("Категория обновлена")
    if callback.message:
        await callback.message.edit_text(
            await _build_tx_confirmation(user_id, tx_id),
            reply_markup=keyboards.transaction_actions(tx_id),
        )


@router.callback_query(F.data.startswith("tx:menu:"))
async def on_tx_menu(callback: CallbackQuery) -> None:
    """Вернуться к действиям операции."""
    if not _is_allowed(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    tx_id = int(callback.data.split(":")[2])
    await callback.answer()
    if callback.message:
        await callback.message.edit_reply_markup(
            reply_markup=keyboards.transaction_actions(tx_id)
        )


@router.callback_query(F.data.startswith("tx:amt:"))
async def on_tx_amount(callback: CallbackQuery, state: FSMContext) -> None:
    """Запросить новую сумму операции (FSM)."""
    if not _is_allowed(callback.from_user.id, callback.from_user.username):
        await callback.answer("Нет доступа", show_alert=True)
        return
    tx_id = int(callback.data.split(":")[2])
    await state.set_state(TxEdit.waiting_amount)
    await state.update_data(tx_id=tx_id)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "✏️ Введите новую сумму, например <code>350.50</code>:"
        )


def _reminder_undo_keyboard(habit_id: int, log_date: str) -> InlineKeyboardMarkup:
    """Клавиатура «↩️ Отменить» после отметки в напоминании."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="↩️ Отменить", callback_data=f"habit:undo:{habit_id}:{log_date}"
                )
            ]
        ]
    )


async def _reminder_state_text(habit: dict | None, log_date: str, action: str) -> str:
    """Текст напоминания после действия — видимая обратная связь в чате."""
    icon = habit["icon"] if habit else ""
    title = habit["title"] if habit else ""
    label = f"{icon} {title}".strip()
    if action == "done":
        return f"✅ <b>Выполнено:</b> {label}".strip()
    if action == "skip":
        return f"⏭ <b>Пропущено:</b> {label}".strip()
    log = await habits.get_log(habit["id"], log_date) if habit else None
    value = int((log or {}).get("value") or 0)
    target = int(habit["target_value"] or 1) if habit else 0
    return f"➕ {label}: <b>{value}/{target}</b>".strip()


async def _edit_reminder(
    callback: CallbackQuery, text: str, kb: InlineKeyboardMarkup | None
) -> None:
    """Отредактировать сообщение-напоминание (устойчиво к «не изменилось»)."""
    if callback.message is None:
        return
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass


@router.callback_query(F.data.startswith("habit:done:"))
async def on_habit_done(callback: CallbackQuery) -> None:
    _, _, habit_id, log_date = callback.data.split(":")
    habit = await habits.get_habit(callback.from_user.id, int(habit_id))
    value = int(habit["target_value"]) if habit and habit["habit_type"] == habits.COUNTER else None
    await habits.log_habit(
        callback.from_user.id, int(habit_id), log_date, habits.STATUS_DONE, value=value
    )
    title = f"{habit['icon']} {habit['title']}".strip() if habit else ""
    await callback.answer(f"✅ {title}".strip() or "✅ Отмечено")
    await _edit_reminder(
        callback,
        await _reminder_state_text(habit, log_date, "done"),
        _reminder_undo_keyboard(int(habit_id), log_date),
    )


@router.callback_query(F.data.startswith("habit:step:"))
async def on_habit_step(callback: CallbackQuery) -> None:
    _, _, habit_id, log_date = callback.data.split(":")
    log = await habits.increment_habit(callback.from_user.id, int(habit_id), log_date=log_date)
    habit = await habits.get_habit(callback.from_user.id, int(habit_id))
    unit = habit["unit"] if habit else ""
    await callback.answer(f"➕ {log['value']} {unit}".strip())
    is_counter = bool(habit and habit["habit_type"] == habits.COUNTER)
    await _edit_reminder(
        callback,
        await _reminder_state_text(habit, log_date, "step"),
        keyboards.habit_actions(int(habit_id), log_date, is_counter),
    )


@router.callback_query(F.data.startswith("habit:snooze:"))
async def on_habit_snooze(callback: CallbackQuery) -> None:
    _, _, habit_id = callback.data.split(":")
    habit = await habits.get_habit(callback.from_user.id, int(habit_id))
    log_date = await habits.local_date_str(callback.from_user.id)
    title = f"{habit['icon']} {habit['title']}".strip() if habit else ""
    await callback.answer("⏰ Отложено на 30 минут", show_alert=False)
    if habit is not None:
        await _edit_reminder(
            callback,
            f"⏰ <b>Отложено:</b> {title}".strip(),
            keyboards.habit_actions(
                int(habit_id), log_date, habit["habit_type"] == habits.COUNTER
            ),
        )


@router.callback_query(F.data.startswith("habit:tomorrow:"))
async def on_habit_tomorrow(callback: CallbackQuery) -> None:
    """Перенести задачу на завтра — то же время напоминания."""
    _, _, habit_id, log_date = callback.data.split(":")
    habit = await habits.get_habit(callback.from_user.id, int(habit_id))
    try:
        new_date = await habits.postpone_task(callback.from_user.id, int(habit_id), log_date)
    except ValueError as exc:
        await callback.answer(f"⚠️ {exc}", show_alert=True)
        return
    title = f"{habit['icon']} {habit['title']}".strip() if habit else ""
    await callback.answer(f"📅 Перенесено на {new_date}")
    await _edit_reminder(
        callback,
        f"📅 <b>Перенесено на завтра:</b> {title} — {new_date}".strip(),
        None,
    )


@router.callback_query(F.data.startswith("habit:skip:"))
async def on_habit_skip(callback: CallbackQuery) -> None:
    _, _, habit_id, log_date = callback.data.split(":")
    habit = await habits.get_habit(callback.from_user.id, int(habit_id))
    await habits.log_habit(
        callback.from_user.id, int(habit_id), log_date, habits.STATUS_SKIPPED
    )
    title = f"{habit['icon']} {habit['title']}".strip() if habit else ""
    await callback.answer(f"⏭ {title}".strip() or "⏭ Пропущено")
    await _edit_reminder(
        callback,
        await _reminder_state_text(habit, log_date, "skip"),
        _reminder_undo_keyboard(int(habit_id), log_date),
    )


@router.callback_query(F.data.startswith("habit:undo:"))
async def on_habit_undo(callback: CallbackQuery) -> None:
    """Снять отметку из напоминания и вернуть исходные кнопки."""
    _, _, habit_id, log_date = callback.data.split(":")
    await habits.clear_log(callback.from_user.id, int(habit_id), log_date)
    habit = await habits.get_habit(callback.from_user.id, int(habit_id))
    await callback.answer("↩️ Отменено")
    if habit is None:
        return
    text = f"🔔 Напоминание: {habit['icon']} <b>{habit['title']}</b>"
    await _edit_reminder(
        callback,
        text,
        keyboards.habit_actions(
            int(habit_id), log_date, habit["habit_type"] == habits.COUNTER, habit["kind"]
        ),
    )


# --------------------------- Вечерний чек-ин (единое сообщение) ---------------------------


async def _apply_checkin_action(
    user_id: int, action: str, habit_id: int, log_date: str
) -> str:
    """Выполнить действие над привычкой из чек-ина и вернуть текст тоста."""
    habit = await habits.get_habit(user_id, habit_id)
    if action == "done":
        value = int(habit["target_value"]) if habit and habit["habit_type"] == habits.COUNTER else None
        await habits.log_habit(user_id, habit_id, log_date, habits.STATUS_DONE, value=value)
        return f"✅ {habit['icon']} {habit['title']}" if habit else "✅ Отмечено"
    if action == "step":
        log = await habits.increment_habit(user_id, habit_id, log_date=log_date)
        unit = habit["unit"] if habit else ""
        return f"➕ {log['value']} {unit}".strip()
    await habits.log_habit(user_id, habit_id, log_date, habits.STATUS_SKIPPED)
    return "⏭ Пропущено"


async def _refresh_checkin(callback: CallbackQuery, part: str = "evening") -> None:
    """Перерисовать сообщение брифинга/чек-ина: живой чек-лист + единая клавиатура."""
    if callback.message is None:
        return
    if part == "morning":
        text, keyboard = await notifications.format_morning_briefing(callback.from_user.id)
    else:
        text, keyboard = await notifications.format_evening_checkin(callback.from_user.id)
    try:
        await callback.message.edit_text(text, reply_markup=keyboard)
    except TelegramBadRequest:
        # Контент не изменился (двойной тап) — просто игнорируем.
        pass


@router.callback_query(F.data.startswith("chk:") | F.data.startswith("mor:"))
async def on_checkin_action(callback: CallbackQuery) -> None:
    """Действия из вечернего чек-ина и утреннего брифинга (адресно по привычке)."""
    prefix, action, habit_id, log_date = callback.data.split(":")
    toast = await _apply_checkin_action(
        callback.from_user.id, action, int(habit_id), log_date
    )
    await callback.answer(toast)
    await _refresh_checkin(callback, "morning" if prefix == "mor" else "evening")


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


@router.callback_query(F.data.startswith("nut:del:"))
async def on_nutrition_delete(callback: CallbackQuery) -> None:
    entry_id = int(callback.data.split(":")[2])
    ok = await nutrition.delete_entry(callback.from_user.id, entry_id)
    await callback.answer("Запись удалена" if ok else "Не найдено")
    if ok and callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
