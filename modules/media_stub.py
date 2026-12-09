"""Распознавание чеков (GigaChat Vision).

Протокол `ReceiptRecognizer` с реализациями:
- `NullRecognizer` — заглушка (Vision выключен, по умолчанию);
- `GigaChatVisionRecognizer` — реальный вызов GigaChat (lazy import httpx).

Особенности GigaChat API:
- авторизация через OAuth (ключ авторизации = base64(client_id:client_secret));
- изображение сначала загружается в хранилище (`POST /files`, purpose=general),
  затем передаётся в `chat/completions` через `attachments: [file_id]`;
- для изображений нужна модель GigaChat-Pro или GigaChat-Max.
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

        try:
            token = await self._get_token()
            async with httpx.AsyncClient(
                verify=False, timeout=self.settings.gigachat_timeout
            ) as client:
                file_id = await self._upload(client, token, image_bytes)
                payload = {
                    "model": self.settings.gigachat_model,
                    "temperature": 0,
                    "messages": [
                        {"role": "user", "content": RECEIPT_PROMPT, "attachments": [file_id]}
                    ],
                }
                headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
                response = await client.post(
                    f"{self._base_url}/chat/completions", headers=headers, json=payload
                )
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                await self._delete_file(client, token, file_id)

            data = _parse_receipt_json(content)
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
