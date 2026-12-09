"""Общий реестр рантайм-объектов (бот), доступный из REST-роутов.

Нужен, чтобы эндпоинты FastAPI могли отправлять сообщения/документы от имени бота
(например, экспорт Excel в чат) без прямой зависимости от main.py.
"""

from __future__ import annotations

from aiogram import Bot

_bot: Bot | None = None


def set_bot(bot: Bot) -> None:
    """Зарегистрировать активный экземпляр бота."""
    global _bot
    _bot = bot


def get_bot() -> Bot | None:
    """Вернуть активный экземпляр бота (или None, если ещё не создан)."""
    return _bot
