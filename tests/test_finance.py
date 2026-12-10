"""Тесты парсера финансов и форматирования."""

from __future__ import annotations

from api.schemas import rubles_to_cents
from modules.finance import INCOME, format_money, normalize_comment, parse_transaction


def test_parse_expense_plain() -> None:
    result = parse_transaction("350 кофе")
    assert result is not None
    assert result.type == "expense"
    assert result.amount_cents == 35000
    assert result.comment == "кофе"


def test_parse_income_plus() -> None:
    result = parse_transaction("+50000 аванс")
    assert result is not None
    assert result.type == INCOME
    assert result.amount_cents == 5000000


def test_parse_with_decimals_and_spaces() -> None:
    assert parse_transaction("1500.50 такси").amount_cents == 150050
    assert parse_transaction("1 500 продукты").amount_cents == 150000


def test_parse_negative_sign() -> None:
    result = parse_transaction("-350 кофе")
    assert result is not None
    assert result.type == "expense"
    assert result.amount_cents == 35000


def test_parse_invalid() -> None:
    assert parse_transaction("привет") is None
    assert parse_transaction("") is None
    assert parse_transaction("0") is None


def test_parse_amount_after_comment() -> None:
    result = parse_transaction("продукты 567")
    assert result is not None
    assert result.type == "expense"
    assert result.amount_cents == 56700
    assert result.comment == "продукты"


def test_parse_income_by_word_both_orders() -> None:
    assert parse_transaction("зарплата 50000").type == INCOME
    assert parse_transaction("50000 зарплата").type == INCOME


def test_parse_expense_by_word() -> None:
    result = parse_transaction("купил кофе 350")
    assert result is not None
    assert result.type == "expense"
    assert result.amount_cents == 35000


def test_parse_type_explicit_flag() -> None:
    assert parse_transaction("350 кофе").type_explicit is False
    assert parse_transaction("+50000 аванс").type_explicit is True
    assert parse_transaction("зарплата 50000").type_explicit is True


def test_format_money() -> None:
    assert format_money(150050).endswith("₽")
    assert "1 500" in format_money(150000)


def test_rubles_to_cents() -> None:
    assert rubles_to_cents(1.5) == 150
    assert rubles_to_cents(None) is None


def test_normalize_comment() -> None:
    assert normalize_comment("  Кофе   LATTE ") == "кофе latte"
    assert normalize_comment("") == ""
    assert normalize_comment("такси\tдом") == "такси дом"
