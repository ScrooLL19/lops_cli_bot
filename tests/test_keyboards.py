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
