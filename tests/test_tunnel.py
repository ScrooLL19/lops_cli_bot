"""Тесты разбора адреса cloudflared Quick Tunnel (без запуска процесса)."""

from __future__ import annotations

from pathlib import Path

from core.config import Settings
from core.tunnel import (
    TUNNEL_URL_RE,
    QuickTunnel,
    binary_asset_name,
    extract_tunnel_url,
    wait_until_ready,
)


def _settings(**overrides) -> Settings:
    base = dict(
        _env_file=None,
        bot_token="test",
        web_port=8080,
        quick_tunnel_protocol="http2",
        cloudflared_tunnel_token="",
        webapp_url="",
    )
    base.update(overrides)
    return Settings(**base)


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


def test_build_command_quick_tunnel() -> None:
    tunnel = QuickTunnel(_settings())
    cmd = tunnel.build_command(Path("/opt/cloudflared"))
    # Сравнение через Path — кроссплатформенно (на Windows разделители другие).
    assert Path(cmd[0]) == Path("/opt/cloudflared")
    assert cmd[1] == "tunnel"
    assert "--url" in cmd
    assert "http://127.0.0.1:8080" in cmd
    assert "--protocol" in cmd
    assert "http2" in cmd
    # IPv4-edge: h2.cftunnel.com (AAAA-only) из РФ недоступен по IPv4.
    assert cmd[cmd.index("--edge-ip-version") + 1] == "4"
    assert "run" not in cmd
    assert "--token" not in cmd


def test_build_command_named_tunnel_uses_token() -> None:
    tunnel = QuickTunnel(_settings(cloudflared_tunnel_token="secret-token"))
    cmd = tunnel.build_command(Path("cloudflared"))
    assert "run" in cmd
    assert "--token" in cmd
    assert "secret-token" in cmd
    assert "--url" not in cmd
    assert cmd[cmd.index("--edge-ip-version") + 1] == "4"


def test_binary_asset_name_is_non_empty() -> None:
    assert binary_asset_name()


async def test_wait_until_ready_times_out_immediately() -> None:
    # timeout=0 → цикл опроса не выполняется, сеть не дёргается.
    assert await wait_until_ready("https://example.invalid", timeout=0) is False
