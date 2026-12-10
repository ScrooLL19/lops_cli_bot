"""Тесты текстового парсера еды и долгов (без Telegram и БД)."""

from __future__ import annotations

from bot.handlers import _parse_debt_text, _parse_food_text
from modules import finance


# --------------------------- Еда ---------------------------


def test_food_weight_before_name() -> None:
    assert _parse_food_text("еда 200 гречка") == {"weight": 200.0, "query": "гречка"}


def test_food_weight_after_name() -> None:
    assert _parse_food_text("съел гречка 150") == {"weight": 150.0, "query": "гречка"}


def test_food_default_weight() -> None:
    assert _parse_food_text("еда банан") == {"weight": 100.0, "query": "банан"}


def test_food_decimal_weight() -> None:
    assert _parse_food_text("еда 250,5 курица") == {"weight": 250.5, "query": "курица"}


def test_food_not_a_food() -> None:
    assert _parse_food_text("350 кофе") is None
    assert _parse_food_text("еда") is None


# --------------------------- Долги ---------------------------


def test_debt_default_owed_to_me() -> None:
    parsed = _parse_debt_text("долг Аня 500")
    assert parsed is not None
    assert parsed["counterparty"] == "Аня"
    assert parsed["amount_cents"] == 50000
    assert parsed["direction"] == finance.DEBT_OWED_TO_ME


def test_debt_i_owe() -> None:
    parsed = _parse_debt_text("я должен Борис 1200")
    assert parsed is not None
    assert parsed["counterparty"] == "Борис"
    assert parsed["amount_cents"] == 120000
    assert parsed["direction"] == finance.DEBT_I_OWE


def test_debt_zanyal_strips_u() -> None:
    parsed = _parse_debt_text("занял у Вика 300")
    assert parsed is not None
    assert parsed["counterparty"] == "Вика"
    assert parsed["amount_cents"] == 30000
    assert parsed["direction"] == finance.DEBT_I_OWE


def test_debt_amount_with_space() -> None:
    parsed = _parse_debt_text("долг Аня 1 200")
    assert parsed is not None
    assert parsed["amount_cents"] == 120000


def test_debt_not_a_debt() -> None:
    assert _parse_debt_text("350 кофе") is None
    assert _parse_debt_text("долг") is None
