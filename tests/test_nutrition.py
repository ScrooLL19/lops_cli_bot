"""Тесты доменного модуля питания (чистые функции, без БД)."""

from __future__ import annotations

from modules.nutrition import scale_macros


def test_scale_macros_per_100g() -> None:
    product = {"calories": 100, "protein": 10, "fat": 5, "carbs": 20}
    result = scale_macros(product, 100)
    assert result["calories"] == 100
    assert result["protein"] == 10
    assert result["carbs"] == 20


def test_scale_macros_half_portion() -> None:
    product = {"calories": 200, "protein": 20, "fat": 10, "carbs": 0}
    result = scale_macros(product, 50)
    assert result["calories"] == 100
    assert result["protein"] == 10
    assert result["fat"] == 5


def test_scale_macros_rounds_to_one_decimal() -> None:
    product = {"calories": 88, "protein": 3.0, "fat": 1.7, "carbs": 15.0}
    result = scale_macros(product, 150)  # ×1.5
    assert result["calories"] == 132
    assert result["protein"] == 4.5
    assert result["carbs"] == 22.5


def test_scale_macros_zero_weight() -> None:
    product = {"calories": 200, "protein": 20, "fat": 10, "carbs": 5}
    result = scale_macros(product, 0)
    assert result == {"calories": 0, "protein": 0, "fat": 0, "carbs": 0}
