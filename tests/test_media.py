"""Тесты парсинга ответа GigaChat Vision (без сетевых вызовов)."""

from __future__ import annotations

from modules.media_stub import _parse_receipt_json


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
