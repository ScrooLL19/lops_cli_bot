"""cloudflared Quick Tunnel: публичный HTTPS-адрес Mini App без аккаунта Cloudflare.

`cloudflared tunnel --url http://127.0.0.1:<port>` печатает в stdout случайный
адрес вида ``https://<random>.trycloudflare.com``. Мы скачиваем бинарь (если его
нет), запускаем туннель, вылавливаем URL и отдаём его наружу через колбэк, чтобы
main.py обновил кнопку меню бота.

Особенности:
- аккаунт/логин Cloudflare не нужен;
- URL меняется при каждом запуске — кнопка меню переустанавливается на лету;
- используется ``--protocol http2 --edge-ip-version 4`` (устойчивее для мобильных
  WebView, чем QUIC; IPv4-адреса ``*.v2.argotunnel.com`` доступны напрямую из РФ,
  тогда как ``h2.cftunnel.com`` отдаёт только AAAA);
- при сбое cloudflared процесс перезапускается бесконечно с экспоненциальным
  backoff (старая схема «5 попыток и капитуляция» оставляла webapp мёртвым до
  рестарта всего сервиса);
- watchdog периодически проверяет публичный адрес туннеля через ``/health`` и
  убивает «зомби-туннель» (процесс жив, соединения мертвы) — цикл перезапуска
  поднимает его заново, в quick-режиме — с новым URL;
- вывод cloudflared логируется, а при ненулевом коде выхода — как ошибка.
"""

from __future__ import annotations

import asyncio
import platform
import re
import socket
import stat
import subprocess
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

    ВНИМАНИЕ: с этой сети (Орион/ТСПУ) публичная проба trycloudflare.com с
    самой платы регулярно получает RST — для внутренних проверок туннеля
    используйте ``tunnel_healthy_locally`` (см. issue 2026-12-30).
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


def _edge_connections() -> int:
    """Сколько установленных соединений cloudflared с эджем (порт 7844).

    -1 — проверить не удалось (ss недоступен): ошибкой считать нельзя.
    """
    try:
        out = subprocess.run(
            ["ss", "-tn", "state", "established"],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except Exception:  # noqa: BLE001
        return -1
    return sum(1 for line in out.splitlines() if ":7844" in line)


async def tunnel_healthy_locally(port: int) -> bool:
    """Живой ли туннель — по косвенным внутренним признакам.

    Публичная проба с платы невозможна: ТСПУ резалит trycloudflare.com
    (incident 2026-12-16). Признаки жизни: контрольное соединение cloudflared
    с эджем (:7844) установлено И локальный webapp отвечает на /health.
    «Зомби» с живым соединением, но битым роутингом это не ловит — но и
    старая публичная проба его не ловила корректно (ложные срабатывания
    из-за ТСПУ убивали рабочий туннель на пустом месте).
    """
    est = await asyncio.to_thread(_edge_connections)
    if est == 0:
        return False
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            response = await client.get(f"http://127.0.0.1:{port}/health")
            return response.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def _resolvable(host: str) -> bool:
    """Есть ли у хоста хотя бы один A/AAAA адрес (без кэша процесса)."""
    try:
        socket.getaddrinfo(host, None)
        return True
    except OSError:
        return False


async def wait_dns_ready(url: str, timeout: float = 420.0, interval: float = 5.0) -> bool:
    """Дождаться, пока адрес туннеля появится в DNS.

    Cloudflare регистрирует quick-tunnel-поддомен в DNS с задержкой до
    нескольких минут после того, как cloudflared уже напечатал URL и поднял
    control-соединение (наблюдение 2026-12-30: ~6 мин). Без этого кнопка
    меню ведёт в NXDOMAIN (``ERR_NAME_NOT_RESOLVED`` на клиенте).
    Резолвим через системный DNS (на плате — статический 77.88.8.8/1.1.1.1).
    """
    host = url.split("//", 1)[-1].split("/", 1)[0]
    if not host:
        return False
    loop = asyncio.get_event_loop()
    waited = 0.0
    while waited < timeout:
        if await loop.run_in_executor(None, _resolvable, host):
            logger.info("DNS туннеля готов: %s", host)
            return True
        await asyncio.sleep(interval)
        waited += interval
    logger.warning("DNS туннеля %s так и не появился за %.0f с", host, timeout)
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
        # Перезапуск бесконечный: пауза растёт от retry_delay до retry_delay_max,
        # но сбрасывается, если процесс прожил дольше stable_run_sec (единичный сбой).
        self.retry_delay = 10
        self.retry_delay_max = 300
        self.stable_run_sec = 120
        # Watchdog: как часто и сколько подряд неудач терпим перед перезапуском.
        self.watchdog_interval = 90
        self.watchdog_failures = 3
        self._proc: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task | None = None
        self._watchdog: asyncio.Task | None = None
        self._stopping = False
        # Именованный туннель (постоянный адрес): если задан токен Cloudflare,
        # запускаем `cloudflared tunnel run --token ...` вместо Quick Tunnel.
        # В этом режиме адрес фиксирован (WEBAPP_URL) и не меняется при рестарте.
        self._named_token = (settings.cloudflared_tunnel_token or "").strip()
        self._named_url = (settings.webapp_url or "").strip()

    def build_command(self, binary: Path) -> list[str]:
        """Команда запуска cloudflared: именованный туннель или Quick Tunnel.

        Именованный режим (постоянный адрес) включается при заданном
        ``CLOUDFLARED_TUNNEL_TOKEN``; иначе — быстрый туннель со случайным адресом.

        ``--edge-ip-version 4`` обязателен в РФ: ``h2.cftunnel.com`` отдаёт только
        AAAA (A-записей нет), а ``region*.v2.argotunnel.com:7844`` доступны по IPv4
        напрямую.
        """
        edge = self.settings.quick_tunnel_edge_ip_version
        if self._named_token:
            # ВАЖНО: --no-autoupdate и --edge-ip-version — опции уровня `tunnel`
            # (до `run`); --token — опция сабкоманды `run`. Неверный порядок
            # даёт «flag provided but not defined» и мгновенный выход (код 0).
            return [
                str(binary),
                "tunnel",
                "--no-autoupdate",
                "--edge-ip-version",
                edge,
                "run",
                "--token",
                self._named_token,
            ]
        return [
            str(binary),
            "tunnel",
            "--url",
            f"http://127.0.0.1:{self.settings.web_port}",
            "--protocol",
            self.settings.quick_tunnel_protocol,
            "--edge-ip-version",
            edge,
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
        self._watchdog = asyncio.create_task(self._watchdog_loop())
        attempt = 0
        delay = self.retry_delay
        # Перезапускаем бесконечно: раньше после 5 попыток webapp оставался мёртвым
        # до рестарта всего сервиса (перебои VPN длились минутами/часами).
        while not self._stopping:
            attempt += 1
            started = time.monotonic()
            code = await self._run_once(binary, on_url)
            if self._stopping:
                return
            # Процесс жил долго — сбой считаем единичным, паузу обнуляем;
            # частые мгновенные смерти разгоняют backoff до retry_delay_max.
            if time.monotonic() - started > self.stable_run_sec:
                delay = self.retry_delay
            logger.warning(
                "cloudflared Quick Tunnel завершился (код %s); попытка %d, "
                "перезапуск через %d с",
                code,
                attempt,
                delay,
            )
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                return
            delay = min(delay * 2, self.retry_delay_max)

    async def _watchdog_loop(self) -> None:
        """Лечит «зомби-туннель»: процесс жив, а публичный адрес не отвечает.

        При серии неудач убиваем cloudflared — ``_run`` перезапустит его, и в
        quick-режиме будет выдан новый рабочий URL (колбэк ``on_url`` обновит
        кнопку меню).
        """
        fails = 0
        seen_url = ""
        while not self._stopping:
            await asyncio.sleep(self.watchdog_interval)
            if self._stopping:
                return
            url, proc = self.url, self._proc
            if not url or proc is None or proc.returncode is not None:
                fails = 0
                continue
            if url != seen_url:
                # Свежий адрес: даём warm-up Cloudflare, в этом тике не судим.
                seen_url = url
                fails = 0
                continue
            if await tunnel_healthy_locally(self.settings.web_port):
                fails = 0
                continue
            fails += 1
            logger.warning(
                "Watchdog: туннель %s не отвечает (%d/%d)",
                url,
                fails,
                self.watchdog_failures,
            )
            if fails >= self.watchdog_failures:
                fails = 0
                logger.warning("Watchdog: убиваю cloudflared для перезапуска туннеля")
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass

    async def _run_once(
        self, binary: Path, on_url: Callable[[str], Awaitable[None]]
    ) -> int | None:
        cmd = self.build_command(binary)
        mode = "named" if self._named_token else "quick"
        # Токен именованного туннеля — секрет: маскируем его в логе команды.
        safe_cmd = [
            "***" if self._named_token and part == self._named_token else part
            for part in cmd
        ]
        logger.info("Запуск cloudflared (%s): %s", mode, " ".join(safe_cmd))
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
        """Остановить туннель и фоновые задачи (основной цикл и watchdog)."""
        self._stopping = True
        for task in (self._task, self._watchdog):
            if task is not None and not task.done():
                task.cancel()
        proc, self._proc = self._proc, None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=5)
            except (ProcessLookupError, asyncio.TimeoutError):
                pass
            except Exception:  # noqa: BLE001
                logger.debug("Не удалось аккуратно остановить cloudflared", exc_info=True)
