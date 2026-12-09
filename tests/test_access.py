"""Тесты управления доступом (чистые функции, без БД и сети)."""

from __future__ import annotations

from core.access import _split_env_users, normalize_username


def test_normalize_username_strips_at_and_lowercases() -> None:
    assert normalize_username("@Ivan") == "ivan"
    assert normalize_username("  @Petrov  ") == "petrov"
    assert normalize_username("petrov") == "petrov"
    assert normalize_username(None) == ""
    assert normalize_username("") == ""


def test_split_env_users_separates_ids_and_names() -> None:
    ids, names = _split_env_users("123, 456, @Ivan, petrov")
    assert ids == {123, 456}
    assert names == {"ivan", "petrov"}


def test_split_env_users_ignores_empty_parts() -> None:
    ids, names = _split_env_users(" , , 42 ,, ")
    assert ids == {42}
    assert names == set()


def test_split_env_users_empty_string() -> None:
    ids, names = _split_env_users("")
    assert ids == set()
    assert names == set()
