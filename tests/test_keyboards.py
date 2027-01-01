"""Тесты inline-клавиатур бота (сборка кнопок, без Telegram API)."""

from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from bot import keyboards


def _callbacks(markup: InlineKeyboardMarkup) -> list[str]:
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def _buttons(markup: InlineKeyboardMarkup):
    return [b for row in markup.inline_keyboard for b in row]


def test_start_keyboard_has_sections_without_report() -> None:
    cb = _callbacks(keyboards.start_keyboard())
    assert "nav:today" in cb
    assert "nav:balance" in cb
    assert "nav:stats" in cb
    assert "nav:food" in cb
    assert "nav:water" in cb
    assert "nav:debts" in cb
    # Кнопка «Отчёт» убрана из сообщений.
    assert "nav:report" not in cb


def test_start_keyboard_hides_finance_when_disabled() -> None:
    cb = _callbacks(keyboards.start_keyboard(finance_on=False))
    assert "nav:today" in cb
    assert "nav:food" in cb
    assert "nav:balance" not in cb
    assert "nav:stats" not in cb
    assert "nav:debts" not in cb


def test_today_keyboard_none_when_finance_disabled() -> None:
    assert keyboards.today_keyboard(finance_on=False) is None
    assert keyboards.today_keyboard(finance_on=True) is not None


def test_keyboards_have_no_webapp_button() -> None:
    # Inline-кнопка «Открыть дашборд» удалена из всех клавиатур.
    for factory in (
        keyboards.start_keyboard,
        keyboards.today_keyboard,
        keyboards.finance_keyboard,
        keyboards.nutrition_keyboard,
        keyboards.debts_keyboard,
    ):
        for button in _buttons(factory()):
            assert button.web_app is None


def test_context_keyboards_are_smaller_than_main_menu() -> None:
    main = len(_callbacks(keyboards.start_keyboard()))
    for factory in (
        keyboards.today_keyboard,
        keyboards.finance_keyboard,
        keyboards.nutrition_keyboard,
        keyboards.debts_keyboard,
    ):
        assert len(_callbacks(factory())) < main


def test_templates_keyboard_builds_tpl_callbacks() -> None:
    templates = [
        {"id": 1, "title": "Кофе", "icon": "☕", "amount": 35000, "category_id": 2},
        {"id": 2, "title": "Такси", "icon": "🚕", "amount": 50000, "category_id": None},
        {"id": 3, "title": "Продукты", "icon": "🛒", "amount": 120000, "category_id": 3},
    ]
    markup = keyboards.templates_keyboard(templates)
    assert markup is not None
    assert _callbacks(markup) == ["tpl:1", "tpl:2", "tpl:3"]
    assert "Кофе" in markup.inline_keyboard[0][0].text


def test_templates_keyboard_none_when_empty() -> None:
    assert keyboards.templates_keyboard([]) is None


def test_transaction_actions_has_edit_buttons() -> None:
    cb = _callbacks(keyboards.transaction_actions(7))
    assert "tx:cancel:7" in cb
    assert "tx:type:7" in cb
    assert "tx:cat:7" in cb
    assert "tx:amt:7" in cb


def test_type_choice_keyboard() -> None:
    cb = _callbacks(keyboards.type_choice_keyboard())
    assert "flow:type:expense" in cb
    assert "flow:type:income" in cb
    assert "flow:cancel" in cb


def test_category_picker_keyboard() -> None:
    cats = [{"id": 1, "name": "Еда", "icon": "🍔"}, {"id": 2, "name": "Транспорт", "icon": "🚕"}]
    cb = _callbacks(keyboards.category_picker_keyboard(5, cats))
    assert "tx:set:5:1" in cb
    assert "tx:set:5:2" in cb
    assert "tx:menu:5" in cb


def test_checkin_keyboard_builds_chk_callbacks() -> None:
    pending = [
        {"id": 1, "icon": "💧", "title": "Пить воду", "habit_type": "counter"},
        {"id": 2, "icon": "🧘", "title": "Медитация", "habit_type": "boolean"},
    ]
    kb = keyboards.checkin_keyboard(pending, "2026-12-10", "chk")
    assert kb is not None
    cb = _callbacks(kb)
    # Каждая привычка адресна (свой id в callback).
    assert "chk:done:1:2026-12-10" in cb
    assert "chk:done:2:2026-12-10" in cb
    assert "chk:skip:1:2026-12-10" in cb
    # «Шаг» только у счётчика.
    assert "chk:step:1:2026-12-10" in cb
    assert "chk:step:2:2026-12-10" not in cb
    # Кнопка-привычка подписана названием.
    labels = [b.text for b in _buttons(kb)]
    assert "✅ 💧 Пить воду" in labels
    # Один ряд на привычку (компактная вёрстка без «стены»).
    assert len(kb.inline_keyboard) == 2
    # Действия — короткие иконки в том же ряду.
    assert "➕" in labels
    assert "⏭" in labels


def test_checkin_keyboard_truncates_long_title() -> None:
    items = [{"id": 1, "icon": "📚", "title": "Очень длинное название привычки", "habit_type": "boolean"}]
    kb = keyboards.checkin_keyboard(items, "2026-12-10", "mor")
    assert kb is not None
    assert len(kb.inline_keyboard) == 1
    assert kb.inline_keyboard[0][0].text.endswith("…")


def test_preview_keyboard_has_dev_callbacks() -> None:
    cb = _callbacks(keyboards.preview_keyboard())
    for kind in ("morning", "evening", "reminder", "recurring", "weekly", "backup"):
        assert f"dev:{kind}" in cb
    assert "dev:close" in cb


def test_checkin_keyboard_morning_prefix() -> None:
    items = [{"id": 7, "icon": "😴", "title": "Сон 7+", "habit_type": "boolean"}]
    kb = keyboards.checkin_keyboard(items, "2026-12-10", "mor")
    assert kb is not None
    cb = _callbacks(kb)
    assert "mor:done:7:2026-12-10" in cb
    assert "mor:skip:7:2026-12-10" in cb


def test_checkin_keyboard_empty_is_none() -> None:
    assert keyboards.checkin_keyboard([], "2026-12-10", "chk") is None
    assert keyboards.checkin_keyboard([], "2026-12-10", "mor") is None
