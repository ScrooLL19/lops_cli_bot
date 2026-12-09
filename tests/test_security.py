"""Тесты валидации Telegram initData."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest

from core.security import AuthError, parse_user, verify_init_data

BOT_TOKEN = "123456:TEST_TOKEN"


def _make_init_data(user: dict, bot_token: str = BOT_TOKEN) -> str:
    data = {"auth_date": str(int(time.time())), "user": json.dumps(user, separators=(",", ":"))}
    check_string = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


def test_valid_init_data() -> None:
    user = {"id": 42, "username": "tester"}
    init_data = _make_init_data(user)
    pairs = verify_init_data(init_data, BOT_TOKEN)
    parsed = parse_user(pairs)
    assert parsed.id == 42
    assert parsed.username == "tester"


def test_tampered_init_data_raises() -> None:
    init_data = _make_init_data({"id": 42}) + "extra"
    with pytest.raises(AuthError):
        verify_init_data(init_data, BOT_TOKEN)


def test_wrong_token_raises() -> None:
    init_data = _make_init_data({"id": 42})
    with pytest.raises(AuthError):
        verify_init_data(init_data, "999:OTHER")
