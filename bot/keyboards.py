"""Inline- и reply-клавиатуры для Telegram-бота LOPS."""

from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    WebAppInfo,
)

# Форматы callback_data:
#   nav:<section>                     (today/balance/stats/food/water/debts)
#   tpl:<template_id>                 (быстрая трата из шаблона)
#   tx:cancel:<transaction_id>
#   habit:done:<habit_id>:<log_date>
#   habit:step:<habit_id>:<log_date>
#   habit:snooze:<habit_id>
#   habit:skip:<habit_id>:<log_date>
#   rec:pay:<recurring_id>
#   nut:del:<entry_id>


def transaction_actions(transaction_id: int) -> InlineKeyboardMarkup:
    """Кнопка отмены ошибочной записи."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="↩️ Отменить запись", callback_data=f"tx:cancel:{transaction_id}"
                )
            ]
        ]
    )


def nutrition_actions(entry_id: int) -> InlineKeyboardMarkup:
    """Кнопка удаления записи о приёме пищи."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Удалить запись", callback_data=f"nut:del:{entry_id}")]
        ]
    )


def habit_actions(habit_id: int, log_date: str, is_counter: bool) -> InlineKeyboardMarkup:
    """Кнопки отметки привычки в напоминании/чек-ине."""
    row: list[InlineKeyboardButton] = [
        InlineKeyboardButton(text="✅ Готово", callback_data=f"habit:done:{habit_id}:{log_date}")
    ]
    if is_counter:
        row.append(
            InlineKeyboardButton(text="➕ Шаг", callback_data=f"habit:step:{habit_id}:{log_date}")
        )
    keyboard = [row]
    keyboard.append(
        [
            InlineKeyboardButton(text="⏰ Отложить", callback_data=f"habit:snooze:{habit_id}"),
            InlineKeyboardButton(text="⏭ Пропустить", callback_data=f"habit:skip:{habit_id}:{log_date}"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def recurring_actions(recurring_id: int) -> InlineKeyboardMarkup:
    """Кнопка быстрой фиксации оплаты регулярного платежа."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Оплачено", callback_data=f"rec:pay:{recurring_id}"
                )
            ]
        ]
    )


def start_keyboard() -> InlineKeyboardMarkup:
    """Главное меню разделов бота (для /start и /help). Без кнопки «Отчёт»/дашборда."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="☀️ Сегодня", callback_data="nav:today"),
                InlineKeyboardButton(text="💰 Баланс", callback_data="nav:balance"),
            ],
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="nav:stats"),
                InlineKeyboardButton(text="🍽 Питание", callback_data="nav:food"),
            ],
            [
                InlineKeyboardButton(text="💧 Вода", callback_data="nav:water"),
                InlineKeyboardButton(text="💳 Долги", callback_data="nav:debts"),
            ],
        ]
    )


def today_keyboard() -> InlineKeyboardMarkup:
    """Кнопки, уместные на сводке «Сегодня» (не повторяем всё меню)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💰 Баланс", callback_data="nav:balance"),
                InlineKeyboardButton(text="📊 Статистика", callback_data="nav:stats"),
            ],
            [InlineKeyboardButton(text="💳 Долги", callback_data="nav:debts")],
        ]
    )


def finance_keyboard() -> InlineKeyboardMarkup:
    """Кнопки для финансовых сообщений (баланс/статистика)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💰 Баланс", callback_data="nav:balance"),
                InlineKeyboardButton(text="📊 Статистика", callback_data="nav:stats"),
            ],
            [
                InlineKeyboardButton(text="💳 Долги", callback_data="nav:debts"),
                InlineKeyboardButton(text="☀️ Сегодня", callback_data="nav:today"),
            ],
        ]
    )


def nutrition_keyboard() -> InlineKeyboardMarkup:
    """Кнопки для раздела «Питание» (еда/вода)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🍽 Питание", callback_data="nav:food"),
                InlineKeyboardButton(text="💧 Вода", callback_data="nav:water"),
            ],
            [InlineKeyboardButton(text="☀️ Сегодня", callback_data="nav:today")],
        ]
    )


def debts_keyboard() -> InlineKeyboardMarkup:
    """Кнопки для раздела «Долги»."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💰 Баланс", callback_data="nav:balance"),
                InlineKeyboardButton(text="☀️ Сегодня", callback_data="nav:today"),
            ]
        ]
    )


def templates_keyboard(templates: list[dict]) -> InlineKeyboardMarkup | None:
    """Кнопки быстрого добавления трат из шаблонов (callback ``tpl:<id>``)."""
    if not templates:
        return None
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for template in templates[:10]:
        icon = template.get("icon") or "💸"
        title = template.get("title") or ""
        label = f"{icon} {title}".strip()
        row.append(
            InlineKeyboardButton(text=label[:60], callback_data=f"tpl:{template['id']}")
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def dashboard_reply_keyboard(webapp_url: str | None) -> ReplyKeyboardMarkup | None:
    """Постоянная reply-кнопка «📊 Дашборд» у строки ввода (открывает Mini App)."""
    if not webapp_url or not webapp_url.startswith("https://"):
        return None
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📊 Дашборд", web_app=WebAppInfo(url=webapp_url))]],
        resize_keyboard=True,
        is_persistent=True,
    )
