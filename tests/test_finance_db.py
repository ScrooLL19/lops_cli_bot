"""Интеграционные тесты финансов с временной БД (правка операций)."""

from __future__ import annotations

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
