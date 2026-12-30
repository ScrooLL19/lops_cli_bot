"""cloudflared именованный туннель: постоянный публичный HTTPS-адрес Mini App.

``cloudflared tunnel run --token ...`` подключается к Cloudflare; ingress-правила
настроены на стороне Cloudflare (Zero Trust → Networks → Tunnels), а публичный
адрес фиксирован через ``WEBAPP_URL`` (например, ``https://lops.barab.ru``) и не
меняется при рестартах.

Особенности:
- бинарь скачивается автоматически, если его нет;
- используется ``--edge-ip-version 4`` (IPv4-адреса ``*.v2.argotunnel.com``
  доступны напрямую из РФ, тогда как ``h2.cftunnel.com`` отдаёт только AAAA);
- при сбое cloudflared процесс перезапускается бесконечно с экспоненциальным
  backoff (старая схема «5 попыток и капитуляция» оставляла webapp мёртвым до
  рестарта всего сервиса);
- watchdog проверяет туннель по внутренним признакам (эдж-соединение :7844 +
  локальный /health) и убивает «зомби-туннель» (процесс жив, соединения мертвы);
  публичная проба с платы невозможна — ТСПУ режет трафик;
- вывод cloudflared логируется, а при ненулевом коде выхода — как ошибка.
"""

from __future__ import annotations

import asyncio
import platform
import stat
import subprocess
import time
from collections import deque
from pathlib import Path

import httpx

from core.config import Settings
from core.logging import get_logger

logger = get_logger(__name__)

_RELEASE_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/{name}"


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

    Публичная проба с платы ненадёжна: ТСПУ режет трафик до эджа/туннеля
    (incident 2026-12-16). Признаки жизни: контрольное соединение cloudflared
    с эджем (:7844) установлено И локальный webapp отвечает на /health.
    «Зомби» с живым соединением, но битым роутингом это не ловит — но и
    публичная проба его не ловила корректно (ложные срабатывания из-за ТСПУ
    убивали рабочий туннель на пустом месте).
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


class CloudflaredTunnel:
    """Жизненный цикл процесса cloudflared (именованный туннель, перезапуск при сбое)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._token = (settings.cloudflared_tunnel_token or "").strip()
        # Постоянный адрес Mini App: задаётся через WEBAPP_URL, не меняется при рестарте.
        self.url = (settings.webapp_url or "").strip()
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

    def build_command(self, binary: Path) -> list[str]:
        """Команда запуска именованного туннеля (``tunnel run --token ...``).

        ВАЖНО: --no-autoupdate и --edge-ip-version — опции уровня `tunnel`
        (до `run`); --token — опция сабкоманды `run`. Неверный порядок даёт
        «flag provided but not defined» и мгновенный выход (код 0).

        ``--edge-ip-version 4`` обязателен в РФ: ``h2.cftunnel.com`` отдаёт только
        AAAA (A-записей нет), а ``region*.v2.argotunnel.com:7844`` доступны по IPv4
        напрямую.
        """
        return [
            str(binary),
            "tunnel",
            "--no-autoupdate",
            "--edge-ip-version",
            self.settings.cloudflared_edge_ip_version,
            "run",
            "--token",
            self._token,
        ]

    async def start(self) -> None:
        """Запустить туннель в фоне (не блокирует запуск приложения)."""
        self._stopping = False
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        # Скачивание бинаря может быть долгим — делаем это в фоне, не блокируя старт
        # веб-сервера (иначе первый запуск «зависает» на загрузке cloudflared).
        binary = await ensure_cloudflared(self.settings)
        if binary is None:
            logger.warning("Туннель пропущен: cloudflared недоступен")
            return
        self._watchdog = asyncio.create_task(self._watchdog_loop())
        attempt = 0
        delay = self.retry_delay
        # Перезапускаем бесконечно: раньше после 5 попыток webapp оставался мёртвым
        # до рестарта всего сервиса (перебои VPN длились минутами/часами).
        while not self._stopping:
            attempt += 1
            started = time.monotonic()
            code = await self._run_once(binary)
            if self._stopping:
                return
            # Процесс жил долго — сбой считаем единичным, паузу обнуляем;
            # частые мгновенные смерти разгоняют backoff до retry_delay_max.
            if time.monotonic() - started > self.stable_run_sec:
                delay = self.retry_delay
            logger.warning(
                "cloudflared завершился (код %s); попытка %d, перезапуск через %d с",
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
        """Лечит «зомби-туннель»: процесс жив, а туннель не работает.

        При серии неудач внутренних проверок убиваем cloudflared — ``_run``
        перезапустит его; адрес постоянный, кнопка меню не меняется.
        """
        fails = 0
        while not self._stopping:
            await asyncio.sleep(self.watchdog_interval)
            if self._stopping:
                return
            proc = self._proc
            if proc is None or proc.returncode is not None:
                fails = 0
                continue
            if await tunnel_healthy_locally(self.settings.web_port):
                fails = 0
                continue
            fails += 1
            logger.warning(
                "Watchdog: туннель %s не отвечает (%d/%d)",
                self.url or "(адрес не задан)",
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

    async def _run_once(self, binary: Path) -> int | None:
        cmd = self.build_command(binary)
        # Токен именованного туннеля — секрет: маскируем его в логе команды.
        safe_cmd = [
            "***" if self._token and part == self._token else part for part in cmd
        ]
        logger.info("Запуск cloudflared (named): %s", " ".join(safe_cmd))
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
        output: deque[str] = deque(maxlen=80)
        async for raw_line in self._proc.stdout:
            line = raw_line.decode("utf-8", errors="ignore").rstrip()
            output.append(line)
            logger.debug("cloudflared: %s", line)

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
