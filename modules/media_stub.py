"""Распознавание изображений (GigaChat Vision): чеки и еда/КБЖУ.

Протокол `ImageRecognizer` с реализациями:
- `NullRecognizer` — заглушка (Vision выключен, по умолчанию);
- `GigaChatVisionRecognizer` — реальный вызов GigaChat (lazy import httpx).

Особенности GigaChat API:
- авторизация через OAuth (ключ авторизации = base64(client_id:client_secret));
- изображение сначала загружается в хранилище (`POST /files`, purpose=general),
  затем передаётся в `chat/completions` через `attachments: [file_id]`;
- для изображений нужны модели с vision (GigaChat-3-Ultra / -2-Max / -Pro);
- тип изображения (чек или еда) модель определяет сама через function calling
  (`function_call="auto"`): вызывается либо `extract_receipt`, либо `extract_food`.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from core.config import Settings, get_settings
from core.logging import get_logger

logger = get_logger(__name__)

GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"

RECOGNITION_PROMPT = (
    "Определи содержимое изображения. "
    "Если это кассовый чек — вызови функцию extract_receipt. "
    "Если это еда, блюдо или напиток — вызови функцию extract_food и заполни все поля. "
    "Вес порции обязателен: если он не указан, оцени его по ориентирам — "
    "тарелка ≈ 300–400 г, чашка/кружка ≈ 200–250 мл, стакан ≈ 200 мл, "
    "ладонь мяса или рыбы ≈ 120–150 г, порция гарнира ≈ 150–200 г. "
    "Учитывай способ приготовления и заправку: жареное, с маслом, майонезом или соусом "
    "калорийнее, чем варёное, на пару или гриль. "
    "КБЖУ возвращай суммарно для всей видимой порции, а не на 100 г. "
    "Для сложных блюд (суп, салат, паста, гарнир с мясом) перечисли основные ингредиенты с весом. "
    "Если на изображении ни чек, ни еда — не вызывай функции, а коротко ответь текстом."
)

RECEIPT_FUNCTION = {
    "name": "extract_receipt",
    "description": "Вернуть итоговую сумму и список позиций кассового чека",
    "parameters": {
        "type": "object",
        "properties": {
            "total": {"type": "number", "description": "Итоговая сумма в рублях"},
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Название позиции"},
                        "price": {"type": "number", "description": "Цена позиции в рублях"},
                    },
                    "required": ["name", "price"],
                },
            },
        },
        "required": ["total"],
    },
}

FOOD_FUNCTION = {
    "name": "extract_food",
    "description": (
        "Вернуть данные о блюде/еде на фото. Обязательно укажи вес порции и КБЖУ "
        "(калории, белки, жиры, углеводы) — суммарно для всей видимой порции, а не на 100 г. "
        "Не оставляй эти поля пустыми."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "dish": {"type": "string", "description": "Название блюда или напитка"},
            "weight": {
                "type": "number",
                "description": "Примерный вес порции, граммы (обязательное поле)",
            },
            "calories": {"type": "number", "description": "Калорийность всей порции, ккал"},
            "protein": {"type": "number", "description": "Белки во всей порции, г"},
            "fat": {"type": "number", "description": "Жиры во всей порции, г"},
            "carbs": {"type": "number", "description": "Углеводы во всей порции, г"},
            "cooking_method": {
                "type": "string",
                "description": (
                    "Способ приготовления: варёное/жареное/тушёное/запечённое/на пару/гриль/сырое"
                ),
            },
            "dressing": {
                "type": "string",
                "description": "Заправка или соус: масло, майонез, соус, заправка или 'нет'",
            },
            "ingredients": {
                "type": "array",
                "description": "Основные ингредиенты сложного блюда с весом (если применимо)",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Название ингредиента"},
                        "weight": {"type": "number", "description": "Вес ингредиента, граммы"},
                    },
                    "required": ["name"],
                },
            },
        },
        "required": ["dish", "weight", "calories", "protein", "fat", "carbs"],
    },
}

RECOGNITION_FUNCTIONS = [RECEIPT_FUNCTION, FOOD_FUNCTION]


@dataclass
class ReceiptItem:
    name: str
    price: float


@dataclass
class ReceiptResult:
    available: bool
    total: float = 0.0
    items: list[ReceiptItem] = field(default_factory=list)
    raw: str = ""
    error: str | None = None


@dataclass
class FoodResult:
    dish: str
    weight: float = 0.0
    calories: float = 0.0
    protein: float = 0.0
    fat: float = 0.0
    carbs: float = 0.0
    cooking_method: str = ""
    dressing: str = ""
    ingredients: list[dict] = field(default_factory=list)


@dataclass
class VisionResult:
    """Результат распознавания изображения: чек либо еда."""

    available: bool
    kind: str = "unknown"  # "receipt" | "food" | "unknown"
    receipt: ReceiptResult | None = None
    food: FoodResult | None = None
    raw: str = ""
    error: str | None = None


@runtime_checkable
class ImageRecognizer(Protocol):
    """Интерфейс распознавателя изображений."""

    async def recognize(self, image_bytes: bytes) -> VisionResult:
        ...


class NullRecognizer:
    """Заглушка: распознавание недоступно."""

    async def recognize(self, image_bytes: bytes) -> VisionResult:
        return VisionResult(
            available=False,
            error="Распознавание отключено (VISION_ENABLED=false).",
        )


def _parse_receipt_json(content: str) -> dict:
    """Достать JSON-объект из текстового ответа модели (в т.ч. из ```json ... ```)."""
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def _function_call(message: dict) -> tuple[str | None, object]:
    """Достать имя и `arguments` вызванной функции.

    Поддерживаем оба формата: legacy `function_call` (GigaChat)
    и OpenAI-совместимый `tool_calls[*].function`.
    """
    call = message.get("function_call") or {}
    name = call.get("name")
    args = call.get("arguments")
    if args:
        return name, args
    for tool_call in message.get("tool_calls") or []:
        fn = tool_call.get("function") or {}
        if fn.get("arguments"):
            return fn.get("name"), fn.get("arguments")
    return name, None


def _extract_vision_data(message: dict) -> tuple[str, dict]:
    """Определить тип (`receipt`/`food`) и достать данные из ответа модели.

    Приоритет — `function_call` (имя функции задаёт тип). Если его нет,
    разбираем `content` как JSON и определяем тип по ключам.
    """
    name, args = _function_call(message)
    if args is None:
        content = message.get("content") or ""
        if not content.strip():
            raise ValueError(f"Пустой ответ модели: {message!r}")
        data = _parse_receipt_json(content)
        kind = "food" if ("dish" in data and "items" not in data) else "receipt"
        return kind, data

    data = json.loads(args) if isinstance(args, str) else dict(args)
    if name == "extract_food" or ("dish" in data and "items" not in data):
        return "food", data
    return "receipt", data


# Первое число в строке (в т.ч. с десятичным разделителем и знаком).
_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _to_float(value: object) -> float:
    """Привести значение к float, устойчиво к «грязному» формату ответа модели.

    Модель может вернуть число строкой: ``"1 234,56"``, ``"1234.56 ₽"``,
    ``"1 234,56 руб."``, ``"≈500 ккал"``, ``"500-550"``, ``"около 320 г"``.
    Раньше любая посторонняя примесь (≈, ~, «около», диапазон) приводила к тому,
    что значение молча становилось 0. Теперь нормализуем разделители (убираем
    пробелы-разряды, запятую заменяем точкой) и берём первое встреченное число.
    """
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if value is None or isinstance(value, (list, tuple, dict, set)):
        return 0.0
    text = str(value)
    # Неразрывные/узкие пробелы → обычный, затем убираем разделители разрядов.
    text = text.replace("\u00a0", " ").replace("\u202f", " ").replace(" ", "")
    # Запятая как десятичный разделитель (русский формат).
    text = text.replace(",", ".")
    match = _NUMBER_RE.search(text)
    if not match:
        return 0.0
    try:
        return float(match.group())
    except ValueError:
        return 0.0


def _build_receipt(data: dict) -> ReceiptResult:
    items = [
        ReceiptItem(name=str(item.get("name", "")), price=_to_float(item.get("price")))
        for item in data.get("items", [])
    ]
    return ReceiptResult(
        available=True,
        total=_to_float(data.get("total")),
        items=items,
        raw=json.dumps(data, ensure_ascii=False),
    )


def _build_food(data: dict) -> FoodResult:
    food = FoodResult(
        dish=str(data.get("dish", "") or "").strip(),
        weight=_to_float(data.get("weight")),
        calories=_to_float(data.get("calories")),
        protein=_to_float(data.get("protein")),
        fat=_to_float(data.get("fat")),
        carbs=_to_float(data.get("carbs")),
        cooking_method=str(data.get("cooking_method", "") or "").strip(),
        dressing=str(data.get("dressing", "") or "").strip(),
        ingredients=[
            {
                "name": str(item.get("name", "") or "").strip(),
                "weight": _to_float(item.get("weight")),
            }
            for item in (data.get("ingredients") or [])
            if isinstance(item, dict)
        ],
    )
    # Если модель не вернула калории, но дала БЖУ — оценим по коэффициентам Этуотера.
    if food.calories <= 0 and (food.protein or food.fat or food.carbs):
        food.calories = round(food.protein * 4 + food.fat * 9 + food.carbs * 4, 1)
    return food


class GigaChatVisionRecognizer:
    """Распознавание изображений через GigaChat Vision (Сбер)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    @property
    def _base_url(self) -> str:
        return self.settings.gigachat_base_url.rstrip("/")

    async def _get_token(self) -> str:
        import httpx  # lazy import

        if self._token and time.time() < self._token_expires_at - 60:
            return self._token

        headers = {
            "Authorization": f"Basic {self.settings.gigachat_credentials}",
            "RqUID": str(uuid.uuid4()),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        }
        data = {"scope": self.settings.gigachat_scope}
        async with httpx.AsyncClient(verify=False, timeout=self.settings.gigachat_timeout) as client:
            response = await client.post(GIGACHAT_OAUTH_URL, headers=headers, data=data)
            response.raise_for_status()
            payload = response.json()

        self._token = payload["access_token"]
        # expires_at — миллисекунды epoch; если нет — считаем 25 минут.
        expires_ms = payload.get("expires_at")
        self._token_expires_at = (
            float(expires_ms) / 1000.0 if expires_ms else time.time() + 1500
        )
        assert self._token is not None
        return self._token

    async def _upload(self, client, token: str, image_bytes: bytes) -> str:
        files = {"file": ("image.jpg", image_bytes, "image/jpeg")}
        data = {"purpose": "general"}
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        response = await client.post(f"{self._base_url}/files", headers=headers, files=files, data=data)
        response.raise_for_status()
        return response.json()["id"]

    async def _delete_file(self, client, token: str, file_id: str) -> None:
        try:
            await client.post(
                f"{self._base_url}/files/{file_id}/delete",
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("Не удалось удалить файл %s: %s", file_id, exc)

    async def recognize(self, image_bytes: bytes) -> VisionResult:
        import httpx  # lazy import

        raw_body = ""
        try:
            token = await self._get_token()
            async with httpx.AsyncClient(
                verify=False, timeout=self.settings.gigachat_timeout
            ) as client:
                file_id = await self._upload(client, token, image_bytes)
                headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
                data: dict | None = None
                kind = "unknown"
                last_error: Exception | None = None
                # Модель изредка отвечает пустым сообщением — делаем один повтор.
                for _ in range(2):
                    payload = {
                        "model": self.settings.gigachat_model,
                        "temperature": 0,
                        "messages": [
                            {"role": "user", "content": RECOGNITION_PROMPT, "attachments": [file_id]}
                        ],
                        "functions": RECOGNITION_FUNCTIONS,
                        "function_call": "auto",
                    }
                    response = await client.post(
                        f"{self._base_url}/chat/completions", headers=headers, json=payload
                    )
                    response.raise_for_status()
                    raw_body = response.text
                    message = response.json()["choices"][0]["message"]
                    try:
                        kind, data = _extract_vision_data(message)
                        break
                    except Exception as exc:  # noqa: BLE001
                        last_error = exc
                        logger.warning("Пустой ответ модели, повтор запроса: %s", exc)
                await self._delete_file(client, token, file_id)

            if data is None:
                raise last_error or ValueError("Не удалось разобрать ответ модели")

            raw = json.dumps(data, ensure_ascii=False)
            if kind == "food":
                return VisionResult(available=True, kind="food", food=_build_food(data), raw=raw)
            return VisionResult(
                available=True, kind="receipt", receipt=_build_receipt(data), raw=raw
            )
        except Exception as exc:  # noqa: BLE001
            if raw_body:
                logger.warning("Сырой ответ GigaChat: %s", raw_body[:2000])
            logger.warning("Ошибка распознавания: %s: %r", type(exc).__name__, exc)
            return VisionResult(available=False, error=f"{type(exc).__name__}: {exc}")


def get_recognizer(settings: Settings | None = None) -> ImageRecognizer:
    """Фабрика распознавателя по конфигу."""
    settings = settings or get_settings()
    if settings.vision_enabled and settings.gigachat_credentials:
        return GigaChatVisionRecognizer(settings)
    return NullRecognizer()
