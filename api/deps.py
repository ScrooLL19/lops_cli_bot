"""Зависимости FastAPI: аутентификация по initData и проверка администратора."""

from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status

from core.config import get_settings
from core.logging import get_logger
from core.security import AuthError, TelegramUser, authenticate

logger = get_logger(__name__)


async def get_current_user(
    x_telegram_init_data: str = Header(default="", alias="X-Telegram-Init-Data"),
) -> TelegramUser:
    """Проверить подпись initData и вернуть пользователя (401 при ошибке)."""
    settings = get_settings()
    try:
        return authenticate(x_telegram_init_data, settings)
    except AuthError as exc:
        has_data = bool(x_telegram_init_data)
        logger.warning(
            "initData отклонён: %s (получено данных: %s, длина: %d)",
            exc,
            has_data,
            len(x_telegram_init_data or ""),
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


async def get_admin_user(
    user: TelegramUser = Depends(get_current_user),
) -> TelegramUser:
    """Только администратор (для эндпоинтов обновления)."""
    settings = get_settings()
    admin_id = settings.admin_id
    if admin_id is not None and user.id != admin_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Требуются права администратора")
    return user
