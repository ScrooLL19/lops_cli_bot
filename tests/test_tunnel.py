"""Тесты именованного туннеля cloudflared (без запуска процесса)."""

from __future__ import annotations

from pathlib import Path

from core.config import Settings
from core.tunnel import CloudflaredTunnel, binary_asset_name


def _settings(**overrides) -> Settings:
    base = dict(
        _env_file=None,
        bot_token="test",
        web_port=8080,
        cloudflared_tunnel_token="secret-token",
        webapp_url="https://lops.example.com",
    )
    base.update(overrides)
    return Settings(**base)


def test_build_command_named_tunnel_uses_token() -> None:
    tunnel = CloudflaredTunnel(_settings())
    cmd = tunnel.build_command(Path("/opt/cloudflared"))
    # Сравнение через Path — кроссплатформенно (на Windows разделители другие).
    assert Path(cmd[0]) == Path("/opt/cloudflared")
    assert cmd[1] == "tunnel"
    assert "run" in cmd
    assert "--token" in cmd
    assert "secret-token" in cmd
    assert "--url" not in cmd
    # IPv4-edge: h2.cftunnel.com (AAAA-only) из РФ недоступен по IPv4.
    assert cmd[cmd.index("--edge-ip-version") + 1] == "4"


def test_build_command_flag_order() -> None:
    # --no-autoupdate/--edge-ip-version — опции уровня `tunnel` (до `run`),
    # --token — опция сабкоманды `run`; неверный порядок ломает запуск.
    tunnel = CloudflaredTunnel(_settings())
    cmd = tunnel.build_command(Path("cloudflared"))
    run_idx = cmd.index("run")
    assert cmd.index("--no-autoupdate") < run_idx
    assert cmd.index("--edge-ip-version") < run_idx
    assert cmd.index("--token") > run_idx


def test_url_is_static_from_webapp_url() -> None:
    tunnel = CloudflaredTunnel(_settings())
    assert tunnel.url == "https://lops.example.com"


def test_binary_asset_name_is_non_empty() -> None:
    assert binary_asset_name()
