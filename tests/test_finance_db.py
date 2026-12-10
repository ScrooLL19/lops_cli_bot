"""Интеграционные тесты финансов с временной БД (правка операций)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from core import database
from core.database import Database
from modules import finance


@pytest.fixture
async def db(tmp_path: Path):
    """Временная БД вместо синглтона: подменяем core.database._db."""
    test_db = Database(tmp_path / "lops_test.db")
    await test_db.connect()
    await test_db.init()
    database._db = test_db
    try:
        yield test_db
    finally:
        await test_db.close()
        database._db = None


async def test_update_transaction_changes_type_and_amount(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    tx_id = await finance.add_transaction(1, finance.EXPENSE, 35000, None, "кофе")
    await finance.update_transaction(1, tx_id, type=finance.INCOME, amount=50000)
    tx = await finance.get_transaction(1, tx_id)
    assert tx is not None
    assert tx["type"] == finance.INCOME
    assert int(tx["amount"]) == 50000


async def test_update_transaction_ignores_unknown_fields(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    tx_id = await finance.add_transaction(1, finance.EXPENSE, 100, None, "x")
    await finance.update_transaction(1, tx_id, bogus="y")  # неизвестное поле — игнор
    tx = await finance.get_transaction(1, tx_id)
    assert int(tx["amount"]) == 100


async def test_today_spending_counts_today_only(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    await finance.add_transaction(1, finance.EXPENSE, 35000, None, "кофе")
    await finance.add_transaction(1, finance.INCOME, 50000, None, "аванс")
    # Операция «позавчера» не должна попасть в сегодняшний факт.
    old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    await finance.add_transaction(1, finance.EXPENSE, 9999, None, "старое", created_at=old)

    result = await finance.today_spending(1)
    assert result["expense"] == 35000
    assert result["income"] == 50000
    assert result["count"] == 2


async def test_upcoming_debts_filters_and_sorts(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    today = datetime.now(timezone.utc).date()
    await finance.create_debt(1, "Аня", 10000, due_date=(today + timedelta(days=3)).isoformat())
    await finance.create_debt(1, "Борис", 20000, due_date=(today + timedelta(days=30)).isoformat())
    await finance.create_debt(1, "Вика", 30000, due_date=(today - timedelta(days=2)).isoformat())
    await finance.create_debt(1, "Гена", 40000, due_date=None)

    result = await finance.upcoming_debts(1, days=7)
    names = [d["counterparty"] for d in result]
    assert names == ["Вика", "Аня"]  # просроченный — первым
    assert result[0]["days_left"] < 0
    assert result[1]["days_left"] == 3


async def test_today_text_returns_string(db) -> None:
    """Регрессия: format_morning_briefing вернул (текст, клавиатура), /today падал."""
    from bot.handlers import _today_text

    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    text = await _today_text(1)
    assert isinstance(text, str)
    assert text


async def _category_name(user_id: int, category_id: int | None) -> str | None:
    if category_id is None:
        return None
    cat = await finance.get_category(user_id, category_id)
    return cat["name"] if cat else None


async def test_resolve_category_matches_keywords(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    cases = {
        "заправка на азс": "Авто",
        "кофейня у дома": "Кофе",
        "аптека рядом": "Аптека",
        "отпуск в турции": "Путешествия",
    }
    for comment, expected in cases.items():
        cat_id = await finance.resolve_category(1, comment, finance.EXPENSE)
        assert await _category_name(1, cat_id) == expected, comment


async def test_resolve_category_prefers_longest_keyword(db) -> None:
    """Самое длинное совпадение побеждает: «театр/кино» в «кинотеатр» > «дом» в «домашний»."""
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    cat_id = await finance.resolve_category(1, "домашний кинотеатр", finance.EXPENSE)
    assert await _category_name(1, cat_id) == "Развлечения"


async def test_resolve_category_falls_back_to_default(db) -> None:
    await database.get_db().ensure_user(1, "tester", timezone_name="UTC")
    expense_id = await finance.resolve_category(1, "qwerty zxcv", finance.EXPENSE)
    assert await _category_name(1, expense_id) == "Прочее"
    income_id = await finance.resolve_category(1, "qwerty zxcv", finance.INCOME)
    assert await _category_name(1, income_id) == "Прочий доход"
