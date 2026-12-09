"""Лёгкие алерты об ошибках: сообщение админу в Telegram с троттлингом.

Используется глобальными обработчиками (FastAPI, aiogram) и планировщиком.
Не бросает исключений и не шлёт чаще одного сообщения на «источник:тип» в N минут.
"""

from __future__ import annotations

import html
import time

from core.config import get_settings
from core.logging import get_logger

logger = get_logger(__name__)

THROTTLE_SECONDS = 300  # не чаще 1 сообщения на ключ в 5 минут
_last_sent: dict[str, float] = {}


async def report_error(source: str, exc: BaseException) -> None:
    """Отправить админу сообщение об ошибке (с троттлингом). Никогда не бросает."""
    try:
        admin_id = get_settings().admin_id
        if not admin_id:
            return
        key = f"{source}:{type(exc).__name__}"
        now = time.time()
        if now - _last_sent.get(key, 0.0) < THROTTLE_SECONDS:
            return
        _last_sent[key] = now

        from core import runtime

        bot = runtime.get_bot()
        if bot is None:
            return
        text = (
            "🚨 <b>Ошибка в LOPS</b>\n"
            f"Источник: <code>{html.escape(source)}</code>\n"
            f"Тип: <code>{html.escape(type(exc).__name__)}</code>\n"
            f"<pre>{html.escape(str(exc)[:500])}</pre>"
        )
        await bot.send_message(admin_id, text)
    except Exception:  # noqa: BLE001
        logger.exception("Не удалось отправить алерт об ошибке")
