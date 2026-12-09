"""Распознавание чеков (GigaChat Vision).

Протокол `ReceiptRecognizer` с реализациями:
- `NullRecognizer` — заглушка (Vision выключен, по умолчанию);
- `GigaChatVisionRecognizer` — реальный вызов GigaChat (lazy import httpx).

Особенности GigaChat API:
- авторизация через OAuth (ключ авторизации = base64(client_id:client_secret));
- изображение сначала загружается в хранилище (`POST /files`, purpose=general),
  затем передаётся в `chat/completions` через `attachments: [file_id]`;
- для изображений нужны модели с vision (GigaChat-3-Ultra / -2-Max / -Pro);
- структурированный ответ получаем через function calling (строгий JSON).
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from core.config import Settings, get_settings
from core.logging import get_logger

logger = get_logger(__name__)

GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"

RECEIPT_PROMPT = (
    "Ты — ассистент учёта расходов. На изображении кассовый чек. "
    "Извлеки итоговую сумму и список позиций, вызвав функцию extract_receipt."
)

RECEIPT_FUNCTIONS = [
    {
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
]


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


@runtime_checkable
class ReceiptRecognizer(Protocol):
    """Интерфейс распознавателя чеков."""

    async def recognize(self, image_bytes: bytes) -> ReceiptResult:
        ...


class NullRecognizer:
    """Заглушка: распознавание недоступно."""

    async def recognize(self, image_bytes: bytes) -> ReceiptResult:
        return ReceiptResult(
            available=False,
            error="Распознавание чеков отключено (VISION_ENABLED=false).",
        )


def _parse_receipt_json(content: str) -> dict:
    """Достать JSON-объект из ответа модели (в т.ч. из ```json ... ```)."""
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


def _function_arguments(message: dict):
    """Достать `arguments` вызова функции.

    Поддерживаем оба формата: legacy `function_call.arguments` (GigaChat)
    и OpenAI-совместимый `tool_calls[*].function.arguments`.
    """
    args = (message.get("function_call") or {}).get("arguments")
    if args:
        return args
    for tool_call in message.get("tool_calls") or []:
        args = (tool_call.get("function") or {}).get("arguments")
        if args:
            return args
    return None


def _extract_receipt_data(message: dict) -> dict:
    """Достать данные чека из ответа модели.

    Порядок: `function_call.arguments` / `tool_calls[*].function.arguments`
    (строгий JSON — объект или строка), иначе — разбор `content`.
    При полностью пустом ответе бросаем информативную ошибку.
    """
    args = _function_arguments(message)
    if args:
        if isinstance(args, str):
            return json.loads(args)
        return dict(args)
    content = message.get("content") or ""
    if not content.strip():
        raise ValueError(f"Пустой ответ модели: {message!r}")
    return _parse_receipt_json(content)


def _to_float(value: object) -> float:
    """Привести значение к float, устойчиво к русскому формату.

    Модель может вернуть число строкой: ``"1 234,56"``, ``"1234.56 ₽"``,
    ``"1 234,56 руб."``. Нормализуем разделители и убираем символы валюты.
    """
    if isinstance(value, (int, float)):
        return float(value)
    if value is None:
        return 0.0
    text = str(value).strip()
    for token in ("\u00a0", " ", "₽", "руб.", "руб", "р.", "RUB"):
        text = text.replace(token, "")
    text = text.replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return 0.0


class GigaChatVisionRecognizer:
    """Распознавание чека через GigaChat Vision (Сбер)."""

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
        files = {"file": ("receipt.jpg", image_bytes, "image/jpeg")}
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
            logger.debug("Не удалось удалить файл чека %s: %s", file_id, exc)

    async def recognize(self, image_bytes: bytes) -> ReceiptResult:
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
                last_error: Exception | None = None
                # Модель изредка отвечает пустым сообщением — делаем один повтор.
                for _ in range(2):
                    payload = {
                        "model": self.settings.gigachat_model,
                        "temperature": 0,
                        "messages": [
                            {"role": "user", "content": RECEIPT_PROMPT, "attachments": [file_id]}
                        ],
                        "functions": RECEIPT_FUNCTIONS,
                        "function_call": {"name": "extract_receipt"},
                    }
                    response = await client.post(
                        f"{self._base_url}/chat/completions", headers=headers, json=payload
                    )
                    response.raise_for_status()
                    raw_body = response.text
                    message = response.json()["choices"][0]["message"]
                    try:
                        data = _extract_receipt_data(message)
                        break
                    except Exception as exc:  # noqa: BLE001
                        last_error = exc
                        logger.warning("Пустой ответ модели, повтор запроса: %s", exc)
                await self._delete_file(client, token, file_id)

            if data is None:
                raise last_error or ValueError("Не удалось разобрать ответ модели")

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
        except Exception as exc:  # noqa: BLE001
            if raw_body:
                logger.warning("Сырой ответ GigaChat: %s", raw_body[:2000])
            logger.warning("Ошибка распознавания чека: %s: %r", type(exc).__name__, exc)
            return ReceiptResult(available=False, error=f"{type(exc).__name__}: {exc}")


def get_recognizer(settings: Settings | None = None) -> ReceiptRecognizer:
    """Фабрика распознавателя по конфигу."""
    settings = settings or get_settings()
    if settings.vision_enabled and settings.gigachat_credentials:
        return GigaChatVisionRecognizer(settings)
    return NullRecognizer()
