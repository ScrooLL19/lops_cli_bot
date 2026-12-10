"""Тесты разбора ответа GigaChat Vision (без сетевых вызовов)."""

from __future__ import annotations

import pytest

from modules.media_stub import (
    _build_food,
    _extract_vision_data,
    _parse_receipt_json,
    _to_float,
)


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


def test_extract_receipt_from_function_call() -> None:
    message = {
        "function_call": {
            "name": "extract_receipt",
            "arguments": {"total": 300, "items": [{"name": "Хлеб", "price": 45}]},
        }
    }
    kind, data = _extract_vision_data(message)
    assert kind == "receipt"
    assert data["total"] == 300
    assert data["items"][0]["name"] == "Хлеб"


def test_extract_food_from_function_call() -> None:
    message = {
        "function_call": {
            "name": "extract_food",
            "arguments": {"dish": "Овсянка", "calories": 320, "protein": 12},
        }
    }
    kind, data = _extract_vision_data(message)
    assert kind == "food"
    assert data["dish"] == "Овсянка"


def test_extract_food_from_tool_calls_string() -> None:
    message = {
        "content": "",
        "tool_calls": [
            {
                "function": {
                    "name": "extract_food",
                    "arguments": '{"dish": "Салат", "calories": 150}',
                }
            }
        ],
    }
    kind, data = _extract_vision_data(message)
    assert kind == "food"
    assert data["calories"] == 150


def test_extract_fallback_to_content_by_keys() -> None:
    kind, data = _extract_vision_data({"content": '{"dish": "Суп", "calories": 90}'})
    assert kind == "food"
    assert data["dish"] == "Суп"

    kind2, data2 = _extract_vision_data({"content": '{"total": 9, "items": []}'})
    assert kind2 == "receipt"
    assert data2["total"] == 9


def test_extract_empty_raises() -> None:
    with pytest.raises(ValueError):
        _extract_vision_data({"content": ""})


def test_build_food_russian_numbers() -> None:
    food = _build_food(
        {"dish": "Борщ", "weight": "250 г", "calories": "1 234,5", "protein": "5", "fat": "3,2"}
    )
    assert food.dish == "Борщ"
    assert food.weight == 250
    assert food.calories == 1234.5
    assert food.protein == 5
    assert food.fat == 3.2
    assert food.carbs == 0.0


def test_to_float_russian_format() -> None:
    assert _to_float("1 234,56") == 1234.56
    assert _to_float("1 234,56 ₽") == 1234.56
    assert _to_float("1\u00a0234,56 руб.") == 1234.56
    assert _to_float("320 ккал") == 320


def test_to_float_plain_and_invalid() -> None:
    assert _to_float(100) == 100.0
    assert _to_float("250.5") == 250.5
    assert _to_float(None) == 0.0
    assert _to_float("abc") == 0.0


def test_to_float_messy_model_output() -> None:
    """Значения со «мусорными» префиксами/единицами не должны превращаться в 0."""
    assert _to_float("≈500 ккал") == 500
    assert _to_float("~320 г") == 320
    assert _to_float("около 250") == 250
    assert _to_float("500-550") == 500
    assert _to_float("1 234,56 руб.") == 1234.56
    assert _to_float([1, 2]) == 0.0


def test_build_food_derives_calories_from_macros() -> None:
    """Если калории не пришли, но есть БЖУ — оцениваем по коэффициентам Этуотера."""
    food = _build_food({"dish": "Курица", "protein": 10, "fat": 5, "carbs": 20})
    assert food.calories == 165  # 10*4 + 5*9 + 20*4


def test_build_food_with_cooking_details() -> None:
    """Способ приготовления, заправка и ингредиенты разбираются в FoodResult."""
    food = _build_food(
        {
            "dish": "Курица с рисом",
            "weight": 350,
            "calories": 520,
            "protein": 30,
            "fat": 15,
            "carbs": 55,
            "cooking_method": "жареное",
            "dressing": "масло",
            "ingredients": [
                {"name": "курица", "weight": 150},
                {"name": "рис", "weight": "200 г"},
            ],
        }
    )
    assert food.cooking_method == "жареное"
    assert food.dressing == "масло"
    assert len(food.ingredients) == 2
    assert food.ingredients[0]["name"] == "курица"
    assert food.ingredients[0]["weight"] == 150
    assert food.ingredients[1]["weight"] == 200


def test_build_food_new_fields_default_empty() -> None:
    """Без новых полей FoodResult заполняется дефолтами (обратная совместимость)."""
    food = _build_food({"dish": "Яблоко", "calories": 50})
    assert food.cooking_method == ""
    assert food.dressing == ""
    assert food.ingredients == []


def test_food_function_requires_weight() -> None:
    """Вес порции теперь обязателен в схеме функции extract_food."""
    from modules.media_stub import FOOD_FUNCTION

    required = FOOD_FUNCTION["parameters"]["required"]
    assert "weight" in required
    props = FOOD_FUNCTION["parameters"]["properties"]
    assert "cooking_method" in props
    assert "dressing" in props
    assert "ingredients" in props
