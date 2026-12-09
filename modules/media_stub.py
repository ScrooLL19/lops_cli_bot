"""Архитектурная заглушка распознавания чеков (GigaChat Vision).

Протокол `ReceiptRecognizer` с реализациями:
- `NullRecognizer` — заглушка (Vision выключен, по умолчанию);
- `GigaChatVisionRecognizer` — реальный вызов GigaChat (lazy import httpx), включается флагом.

Фундамент заложен сейчас; живой вызов активируется при VISION_ENABLED=true и наличии credentials.
"""

from __future__ import annotations

import base64
import json
import uuid
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from core.config import Settings, get_settings
from core.logging import get_logger

logger = get_logger(__name__)

GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
GIGACHAT_CHAT_URL = "https://gigachat.devices.sberbank.ru/api/v1/chat/completions"

RECEIPT_PROMPT = (
    "Ты — ассистент учёта расходов. На изображении кассовый чек. "
    "Извлеки итоговую сумму и список позиций. Верни строго JSON без пояснений: "
    '{"total": <число в рублях>, "items": [{"name": "<название>", "price": <число>}]}'
)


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


class GigaChatVisionRecognizer:
    """Распознавание чека через GigaChat Vision (Сбер)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._token: str | None = None

    async def _get_token(self) -> str:
        import httpx  # lazy import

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
            self._token = response.json()["access_token"]
        assert self._token is not None
        return self._token

    async def recognize(self, image_bytes: bytes) -> ReceiptResult:
        import httpx  # lazy import

        try:
            token = self._token or await self._get_token()
            encoded = base64.b64encode(image_bytes).decode()
            payload = {
                "model": self.settings.gigachat_model,
                "temperature": 0,
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": RECEIPT_PROMPT},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                            },
                        ],
                    }
                ],
            }
            headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
            async with httpx.AsyncClient(
                verify=False, timeout=self.settings.gigachat_timeout
            ) as client:
                response = await client.post(GIGACHAT_CHAT_URL, headers=headers, json=payload)
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]

            data = json.loads(content)
            items = [
                ReceiptItem(name=str(item.get("name", "")), price=float(item.get("price", 0)))
                for item in data.get("items", [])
            ]
            return ReceiptResult(
                available=True, total=float(data.get("total", 0)), items=items, raw=content
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Ошибка распознавания чека: %s", exc)
            return ReceiptResult(available=False, error=str(exc))


def get_recognizer(settings: Settings | None = None) -> ReceiptRecognizer:
    """Фабрика распознавателя по конфигу."""
    settings = settings or get_settings()
    if settings.vision_enabled and settings.gigachat_credentials:
        return GigaChatVisionRecognizer(settings)
    return NullRecognizer()
