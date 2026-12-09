"""Тесты разбора адреса cloudflared Quick Tunnel (без запуска процесса)."""

from __future__ import annotations

from core.tunnel import TUNNEL_URL_RE, extract_tunnel_url


def test_extract_url_from_cloudflared_output() -> None:
    line = "2026-12-09T15:00:00Z INF |  https://random-words-here.trycloudflare.com  |"
    assert extract_tunnel_url(line) == "https://random-words-here.trycloudflare.com"


def test_extract_url_returns_none_without_match() -> None:
    assert extract_tunnel_url("no url here") is None
    assert extract_tunnel_url("") is None


def test_extract_first_url() -> None:
    text = "a https://abc-def.trycloudflare.com b https://xyz.trycloudflare.com"
    assert extract_tunnel_url(text) == "https://abc-def.trycloudflare.com"


def test_regex_matches_random_slug() -> None:
    match = TUNNEL_URL_RE.search("https://foo-bar-123.trycloudflare.com")
    assert match is not None
    assert match.group(0) == "https://foo-bar-123.trycloudflare.com"
