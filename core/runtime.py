"""Общий реестр рантайм-объектов (бот), доступный из REST-роутов.

Нужен, чтобы эндпоинты FastAPI могли отправлять сообщения/документы от имени бота
(например, экспорт Excel в чат) без прямой зависимости от main.py.
"""

from __future__ import annotations

from aiogram import Bot

_bot: Bot | None = None
_webapp_url: str = ""


def set_bot(bot: Bot) -> None:
    """Зарегистрировать активный экземпляр бота."""
    global _bot
    _bot = bot


def get_bot() -> Bot | None:
    """Вернуть активный экземпляр бота (или None, если ещё не создан)."""
    return _bot


def set_webapp_url(url: str) -> None:
    """Запомнить текущий публичный адрес Mini App (обновляется туннелем на лету)."""
    global _webapp_url
    _webapp_url = url or ""


def get_webapp_url(default: str = "") -> str:
    """Текущий публичный адрес Mini App (или запасной, напр. из .env)."""
    return _webapp_url or default
