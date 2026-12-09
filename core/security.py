"""Валидация Telegram WebApp initData (HMAC-SHA256) и проверка белого списка.

Модуль не зависит от FastAPI — транспортный слой (api/deps.py) использует эти функции.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

from core import access
from core.config import Settings, get_settings

DEFAULT_MAX_AGE_SECONDS = 24 * 60 * 60  # 24 часа


class AuthError(Exception):
    """Ошибка аутентификации по initData."""


@dataclass
class TelegramUser:
    """Пользователь из initData."""

    id: int
    username: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    language_code: str | None = None
    photo_url: str | None = None


def _build_data_check_string(pairs: dict[str, str]) -> str:
    """data_check_string: пары key=value, отсортированные по ключу, через \\n."""
    return "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))


def verify_init_data(
    init_data: str,
    bot_token: str,
    max_age: int = DEFAULT_MAX_AGE_SECONDS,
) -> dict[str, str]:
    """Проверить подпись initData. Возвращает словарь полей (без hash).

    Алгоритм Telegram:
      secret_key = HMAC_SHA256(key="WebAppData", msg=bot_token)
      hash       = HMAC_SHA256(key=secret_key, msg=data_check_string)
    """
    if not init_data:
        raise AuthError("Пустой initData")
    if not bot_token:
        raise AuthError("Не задан BOT_TOKEN")

    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", None)
    if not received_hash:
        raise AuthError("Отсутствует hash в initData")

    data_check_string = _build_data_check_string(pairs)
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    computed_hash = hmac.new(
        secret_key, data_check_string.encode(), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(computed_hash, received_hash):
        raise AuthError("Неверная подпись initData")

    if max_age:
        auth_date = int(pairs.get("auth_date", "0") or 0)
        if auth_date and (time.time() - auth_date) > max_age:
            raise AuthError("initData устарел")

    return pairs


def parse_user(pairs: dict[str, str]) -> TelegramUser:
    """Извлечь пользователя из полей initData."""
    raw = pairs.get("user")
    if not raw:
        raise AuthError("В initData нет пользователя")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:  # pragma: no cover - защита
        raise AuthError("Некорректный JSON пользователя") from exc
    return TelegramUser(
        id=int(data["id"]),
        username=data.get("username"),
        first_name=data.get("first_name"),
        last_name=data.get("last_name"),
        language_code=data.get("language_code"),
        photo_url=data.get("photo_url"),
    )


def is_user_allowed(user: TelegramUser, settings: Settings | None = None) -> bool:
    """Проверить доступ пользователя по белому списку ALLOWED_USERS."""
    settings = settings or get_settings()
    return settings.is_user_allowed(user.id, user.username)


def authenticate(
    init_data: str,
    settings: Settings | None = None,
) -> TelegramUser:
    """Полный цикл: проверка подписи → парсинг пользователя → проверка доступа."""
    settings = settings or get_settings()
    pairs = verify_init_data(init_data, settings.bot_token)
    user = parse_user(pairs)
    if not settings.dev_mode and not access.is_allowed(user.id, user.username):
        raise AuthError("Доступ запрещён")
    return user
