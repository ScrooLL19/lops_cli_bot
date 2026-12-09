"""cloudflared Quick Tunnel: публичный HTTPS-адрес Mini App без аккаунта Cloudflare.

`cloudflared tunnel --url http://127.0.0.1:<port>` печатает в stdout случайный
адрес вида ``https://<random>.trycloudflare.com``. Мы скачиваем бинарь (если его
нет), запускаем туннель, вылавливаем URL и отдаём его наружу через колбэк, чтобы
main.py обновил кнопку меню бота.

Особенности:
- аккаунт/логин Cloudflare не нужен;
- URL меняется при каждом запуске — кнопка меню переустанавливается на лету;
- используется ``--protocol http2`` (устойчивее для мобильных WebView, чем QUIC);
- при сбое cloudflared процесс перезапускается (с небольшим числом попыток);
- вывод cloudflared логируется, а при ненулевом коде выхода — как ошибка.
"""

from __future__ import annotations

import asyncio
import platform
import re
import stat
import time
from collections import deque
from pathlib import Path
from typing import Awaitable, Callable

import httpx

from core.config import Settings
from core.logging import get_logger

logger = get_logger(__name__)

# Случайный адрес быстрого туннеля Cloudflare.
TUNNEL_URL_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

_RELEASE_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/{name}"


def extract_tunnel_url(text: str) -> str | None:
    """Достать адрес trycloudflare.com из строки вывода cloudflared."""
    match = TUNNEL_URL_RE.search(text or "")
    return match.group(0) if match else None


async def wait_until_ready(
    url: str, timeout: float = 90.0, interval: float = 3.0
) -> bool:
    """Дождаться, пока публичный адрес туннеля начнёт отвечать (Cloudflare warm-up).

    Quick Tunnel печатает адрес раньше, чем он становится доступен снаружи
    (Cloudflare: «it may take some time to be reachable»). Опрашиваем ``GET
    {url}/health`` и возвращаем True, как только получим 200. По истечении
    ``timeout`` возвращаем False (вызывающий решает, что делать дальше).
    """
    target = url.rstrip("/") + "/health"
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(target)
                if response.status_code == 200:
                    logger.info("Туннель готов: %s", url)
                    return True
            except Exception:  # noqa: BLE001 — проглотим и попробуем снова
                pass
            await asyncio.sleep(interval)
    return False


def binary_asset_name() -> str:
    """Имя релизного артефакта cloudflared под текущую ОС/архитектуру."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "windows":
        arch = "amd64" if machine in ("amd64", "x86_64") else "386"
        return f"cloudflared-windows-{arch}.exe"
    arch = (
        "arm64"
        if machine in ("aarch64", "arm64")
        else "amd64"
        if machine in ("x86_64", "amd64")
        else "arm"
    )
    return f"cloudflared-linux-{arch}"


async def ensure_cloudflared(settings: Settings) -> Path | None:
    """Вернуть путь к бинарю cloudflared, скачав его при необходимости."""
    path = settings.cloudflared_bin
    if path.is_file():
        return path

    url = _RELEASE_URL.format(name=binary_asset_name())
    logger.info("cloudflared не найден — скачиваю: %s", url)
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=120) as client:
            response = await client.get(url)
            response.raise_for_status()
            path.write_bytes(response.content)
        path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        logger.info("cloudflared установлен: %s", path)
        return path
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось скачать cloudflared: %s", exc)
        return None


class QuickTunnel:
    """Жизненный цикл процесса cloudflared Quick Tunnel (с перезапуском при сбое)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.url: str = ""
        self.max_attempts = 5
        self.retry_delay = 10
        self._proc: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task | None = None
        self._stopping = False
        # Именованный туннель (постоянный адрес): если задан токен Cloudflare,
        # запускаем `cloudflared tunnel run --token ...` вместо Quick Tunnel.
        # В этом режиме адрес фиксирован (WEBAPP_URL) и не меняется при рестарте.
        self._named_token = (settings.cloudflared_tunnel_token or "").strip()
        self._named_url = (settings.webapp_url or "").strip()

    def build_command(self, binary: Path) -> list[str]:
        """Команда запуска cloudflared: именованный туннель или Quick Tunnel.

        Именованный режим (постоянный адрес) включается при заданном
        ``CLOUDFLARE_TUNNEL_TOKEN``; иначе — быстрый туннель со случайным адресом.
        """
        if self._named_token:
            return [str(binary), "tunnel", "--no-autoupdate", "run", "--token", self._named_token]
        return [
            str(binary),
            "tunnel",
            "--url",
            f"http://127.0.0.1:{self.settings.web_port}",
            "--protocol",
            self.settings.quick_tunnel_protocol,
            "--no-autoupdate",
        ]

    async def start(self, on_url: Callable[[str], Awaitable[None]]) -> None:
        """Запустить туннель в фоне (не блокирует запуск приложения)."""
        self._stopping = False
        self._task = asyncio.create_task(self._run(on_url))

    async def _run(self, on_url: Callable[[str], Awaitable[None]]) -> None:
        # Скачивание бинаря может быть долгим — делаем это в фоне, не блокируя старт
        # веб-сервера (иначе первый запуск «зависает» на загрузке cloudflared).
        binary = await ensure_cloudflared(self.settings)
        if binary is None:
            logger.warning("Quick Tunnel пропущен: cloudflared недоступен")
            return
        for attempt in range(1, self.max_attempts + 1):
            code = await self._run_once(binary, on_url)
            if self._stopping:
                return
            logger.warning(
                "cloudflared Quick Tunnel завершился (код %s); перезапуск %d/%d через %d с",
                code,
                attempt,
                self.max_attempts,
                self.retry_delay,
            )
            try:
                await asyncio.sleep(self.retry_delay)
            except asyncio.CancelledError:
                return
        logger.error("Quick Tunnel: исчерпаны попытки запуска cloudflared")

    async def _run_once(
        self, binary: Path, on_url: Callable[[str], Awaitable[None]]
    ) -> int | None:
        cmd = self.build_command(binary)
        mode = "named" if self._named_token else "quick"
        logger.info("Запуск cloudflared (%s): %s", mode, " ".join(cmd))
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось запустить cloudflared: %s", exc)
            return None

        assert self._proc.stdout is not None

        # Именованный туннель не печатает публичный адрес — он задан заранее.
        if self._named_token and self._named_url.startswith("https://") and self._named_url != self.url:
            self.url = self._named_url
            logger.info("Mini App (named tunnel) URL: %s", self._named_url)
            try:
                await on_url(self._named_url)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Ошибка обработки URL туннеля: %s", exc)

        output: deque[str] = deque(maxlen=80)
        async for raw_line in self._proc.stdout:
            line = raw_line.decode("utf-8", errors="ignore").rstrip()
            output.append(line)
            logger.debug("cloudflared: %s", line)
            url = extract_tunnel_url(line)
            if url and url != self.url:
                self.url = url
                logger.info("Mini App Quick Tunnel URL: %s", url)
                try:
                    await on_url(url)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Ошибка обработки URL туннеля: %s", exc)

        code = await self._proc.wait()
        if code not in (0, None):
            logger.error(
                "cloudflared завершился (код %s). Последний вывод:\n%s",
                code,
                "\n".join(output),
            )
        return code

    async def stop(self) -> None:
        """Остановить туннель и фоновую задачу."""
        self._stopping = True
        if self._task is not None and not self._task.done():
            self._task.cancel()
        proc, self._proc = self._proc, None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=5)
            except (ProcessLookupError, asyncio.TimeoutError):
                pass
            except Exception:  # noqa: BLE001
                logger.debug("Не удалось аккуратно остановить cloudflared", exc_info=True)
