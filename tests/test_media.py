"""Тесты парсинга ответа GigaChat Vision (без сетевых вызовов)."""

from __future__ import annotations

import pytest

from modules.media_stub import _extract_receipt_data, _parse_receipt_json, _to_float


def test_parse_plain_json() -> None:
    data = _parse_receipt_json('{"total": 100, "items": []}')
    assert data["total"] == 100
    assert data["items"] == []


def test_parse_fenced_json() -> None:
    text = '```json\n{"total": 250, "items": [{"name": "Кофе", "price": 10}]}\n```'
    data = _parse_receipt_json(text)
    assert data["total"] == 250
    assert data["items"][0]["name"] == "Кофе"


def test_parse_json_with_leading_text() -> None:
    text = 'Вот результат:\n{"total": 42, "items": []}\nГотово.'
    data = _parse_receipt_json(text)
    assert data["total"] == 42


def test_extract_receipt_data_from_function_call_object() -> None:
    message = {
        "function_call": {
            "name": "extract_receipt",
            "arguments": {"total": 300, "items": [{"name": "Хлеб", "price": 45}]},
        }
    }
    data = _extract_receipt_data(message)
    assert data["total"] == 300
    assert data["items"][0]["name"] == "Хлеб"


def test_extract_receipt_data_from_function_call_string() -> None:
    message = {"function_call": {"arguments": '{"total": 5, "items": []}'}}
    assert _extract_receipt_data(message)["total"] == 5


def test_extract_receipt_data_fallback_to_content() -> None:
    message = {"content": '{"total": 9, "items": []}'}
    assert _extract_receipt_data(message)["total"] == 9


def test_to_float_russian_format() -> None:
    assert _to_float("1 234,56") == 1234.56
    assert _to_float("1 234,56 ₽") == 1234.56
    assert _to_float("1\u00a0234,56 руб.") == 1234.56


def test_to_float_plain_and_invalid() -> None:
    assert _to_float(100) == 100.0
    assert _to_float("250.5") == 250.5
    assert _to_float(None) == 0.0
    assert _to_float("abc") == 0.0


def test_extract_receipt_data_from_tool_calls() -> None:
    message = {
        "content": "",
        "tool_calls": [
            {
                "function": {
                    "name": "extract_receipt",
                    "arguments": '{"total": 77, "items": [{"name": "Сыр", "price": 77}]}',
                }
            }
        ],
    }
    data = _extract_receipt_data(message)
    assert data["total"] == 77
    assert data["items"][0]["name"] == "Сыр"


def test_extract_receipt_data_empty_raises() -> None:
    with pytest.raises(ValueError):
        _extract_receipt_data({"content": ""})
