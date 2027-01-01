"""Inline-клавиатуры для Telegram-бота LOPS."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

# Форматы callback_data:
#   nav:<section>                     (today/balance/stats/food/water/debts)
#   tpl:<template_id>                 (быстрая трата из шаблона)
#   flow:type:<income|expense>        (уточнение типа новой операции)
#   flow:cancel                       (отмена уточнения типа)
#   tx:cancel:<transaction_id>
#   tx:type:<transaction_id>          (переключить тип операции)
#   tx:cat:<transaction_id>           (показать выбор категории)
#   tx:set:<transaction_id>:<cat_id>  (установить категорию)
#   tx:amt:<transaction_id>           (запросить новую сумму)
#   tx:menu:<transaction_id>          (вернуться к действиям)
#   habit:done:<habit_id>:<log_date>
#   habit:step:<habit_id>:<log_date>
#   habit:snooze:<habit_id>
#   habit:skip:<habit_id>:<log_date>
#   habit:tomorrow:<habit_id>:<log_date> (задача: перенос на завтра, то же время)
#   chk:done:<habit_id>:<log_date>    (вечерний чек-ин: отметить)
#   chk:step:<habit_id>:<log_date>    (вечерний чек-ин: шаг счётчика)
#   chk:skip:<habit_id>:<log_date>    (вечерний чек-ин: пропустить)
#   mor:done:<habit_id>:<log_date>    (утренний брифинг: отметить)
#   mor:step:<habit_id>:<log_date>    (утренний брифинг: шаг счётчика)
#   mor:skip:<habit_id>:<log_date>    (утренний брифинг: пропустить)
#   rec:pay:<recurring_id>
#   nut:del:<entry_id>
#   habit:undo:<habit_id>:<log_date>   (снять отметку из напоминания)
#   dev:<kind>                         (dev-превью сообщений, только админ)


def transaction_actions(transaction_id: int) -> InlineKeyboardMarkup:
    """Кнопки правки и отмены записи: тип, категория, сумма, отмена."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔀 Тип", callback_data=f"tx:type:{transaction_id}"),
                InlineKeyboardButton(text="🏷 Категория", callback_data=f"tx:cat:{transaction_id}"),
                InlineKeyboardButton(text="✏️ Сумма", callback_data=f"tx:amt:{transaction_id}"),
            ],
            [
                InlineKeyboardButton(
                    text="↩️ Отменить запись", callback_data=f"tx:cancel:{transaction_id}"
                )
            ],
        ]
    )


def type_choice_keyboard() -> InlineKeyboardMarkup:
    """Уточнение типа операции при неоднозначном вводе (callback ``flow:*``)."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➖ Расход", callback_data="flow:type:expense"),
                InlineKeyboardButton(text="➕ Доход", callback_data="flow:type:income"),
            ],
            [InlineKeyboardButton(text="✖️ Отмена", callback_data="flow:cancel")],
        ]
    )


def category_picker_keyboard(
    transaction_id: int, categories: list[dict]
) -> InlineKeyboardMarkup:
    """Список категорий для смены категории операции (callback ``tx:set:<tx>:<cat>``)."""
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for category in categories[:12]:
        label = f"{category.get('icon') or ''} {category.get('name') or ''}".strip()
        row.append(
            InlineKeyboardButton(
                text=label[:40], callback_data=f"tx:set:{transaction_id}:{category['id']}"
            )
        )
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append(
        [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"tx:menu:{transaction_id}")]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def nutrition_actions(entry_id: int) -> InlineKeyboardMarkup:
    """Кнопка удаления записи о приёме пищи."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Удалить запись", callback_data=f"nut:del:{entry_id}")]
        ]
    )


def habit_actions(
    habit_id: int, log_date: str, is_counter: bool, kind: str = "habit"
) -> InlineKeyboardMarkup:
    """Кнопки отметки привычки/задачи в напоминании/чек-ине.

    ``kind``: у задач (``task``/``recurring_task``) вместо часового «Отложить» —
    «📅 На завтра» (перенос на следующий день на то же время).
    """
    row: list[InlineKeyboardButton] = [
        InlineKeyboardButton(text="✅ Готово", callback_data=f"habit:done:{habit_id}:{log_date}")
    ]
    if is_counter:
        row.append(
            InlineKeyboardButton(text="➕ Шаг", callback_data=f"habit:step:{habit_id}:{log_date}")
        )
    keyboard = [row]
    postpone = (
        InlineKeyboardButton(text="⏰ Отложить", callback_data=f"habit:snooze:{habit_id}")
        if kind == "habit"
        else InlineKeyboardButton(
            text="📅 На завтра", callback_data=f"habit:tomorrow:{habit_id}:{log_date}"
        )
    )
    keyboard.append(
        [
            postpone,
            InlineKeyboardButton(text="⏭ Пропустить", callback_data=f"habit:skip:{habit_id}:{log_date}"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def checkin_keyboard(
    items: list[dict], log_date: str, prefix: str = "chk"
) -> InlineKeyboardMarkup | None:
    """Единая клавиатура чек-ина: по одному ряду на незакрытую привычку.

    ``prefix`` — префикс callback (``chk`` — вечерний чек-ин, ``mor`` — утренний
    брифинг). Ряд привычки: кнопка ``✅ <иконка> <название>`` (отметить), затем
    ``➕`` (только счётчики — шаг) и ``⏭`` (пропустить). Один ряд на привычку —
    блоки не сливаются в «стену», высота клавиатуры вдвое меньше.
    Возвращает ``None``, если закрывать нечего.
    """
    if not items:
        return None
    rows: list[list[InlineKeyboardButton]] = []
    for item in items:
        habit_id = item["id"]
        title = item["title"] or ""
        if len(title) > 22:
            title = title[:21] + "…"
        row: list[InlineKeyboardButton] = [
            InlineKeyboardButton(
                text=f"✅ {item['icon']} {title}".strip(),
                callback_data=f"{prefix}:done:{habit_id}:{log_date}",
            )
        ]
        if item.get("habit_type") == "counter":
            row.append(
                InlineKeyboardButton(
                    text="➕", callback_data=f"{prefix}:step:{habit_id}:{log_date}"
                )
            )
        row.append(
            InlineKeyboardButton(
                text="⏭", callback_data=f"{prefix}:skip:{habit_id}:{log_date}"
            )
        )
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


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


def start_keyboard(finance_on: bool = True) -> InlineKeyboardMarkup:
    """Главное меню разделов бота (для /start и /help). Без кнопки «Отчёт»/дашборда."""
    if not finance_on:
        return InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="☀️ Сегодня", callback_data="nav:today"),
                    InlineKeyboardButton(text="🍽 Питание", callback_data="nav:food"),
                ],
                [InlineKeyboardButton(text="💧 Вода", callback_data="nav:water")],
            ]
        )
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


def today_keyboard(finance_on: bool = True) -> InlineKeyboardMarkup | None:
    """Кнопки, уместные на сводке «Сегодня» (не повторяем всё меню)."""
    if not finance_on:
        return None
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


def preview_keyboard() -> InlineKeyboardMarkup:
    """Меню dev-команды ``/preview`` (callback ``dev:<kind>``). Только админ."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="☀️ Утро", callback_data="dev:morning"),
                InlineKeyboardButton(text="🌙 Вечер", callback_data="dev:evening"),
            ],
            [
                InlineKeyboardButton(text="🔔 Напоминание", callback_data="dev:reminder"),
                InlineKeyboardButton(text="📅 Платёж", callback_data="dev:recurring"),
            ],
            [
                InlineKeyboardButton(text="📊 Неделя", callback_data="dev:weekly"),
                InlineKeyboardButton(text="🗄 Бэкап", callback_data="dev:backup"),
            ],
            [InlineKeyboardButton(text="✖️ Закрыть", callback_data="dev:close")],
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
