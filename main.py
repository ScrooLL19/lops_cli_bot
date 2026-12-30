"""Точка входа LOPS: FastAPI (Mini App + REST) + aiogram (polling) + APScheduler в одном процессе."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Awaitable, Callable

import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent, ReplyKeyboardRemove
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api import (
    routes_admin,
    routes_debts,
    routes_finance,
    routes_habits,
    routes_nutrition,
    routes_settings,
    routes_system,
)
from bot import handlers, keyboards
from core import access, error_reporter, runtime
from core.config import BASE_DIR, get_settings
from core.database import init_database
from core.logging import get_logger, setup_logging
from core.scheduler import start_scheduler
from core.tunnel import QuickTunnel, tunnel_healthy_locally, wait_dns_ready

settings = get_settings()
logger = get_logger(__name__)
WEBAPP_DIR = BASE_DIR / "webapp"
# Держим ссылки на фоновые задачи, чтобы их не собрал GC до завершения.
_BG_TASKS: set[asyncio.Task] = set()


def create_app() -> FastAPI:
    """Собрать FastAPI-приложение: системные и доменные роутеры + статика Mini App."""
    app = FastAPI(title="LOPS API", version="1.0.0", docs_url=None, redoc_url=None)

    @app.exception_handler(Exception)
    async def _on_unhandled(request, exc):  # noqa: ANN001
        logger.exception("Необработанная ошибка API: %s", exc)
        await error_reporter.report_error("api", exc)
        return JSONResponse(status_code=500, content={"detail": "Internal Server Error"})

    app.include_router(routes_system.router)
    app.include_router(routes_settings.router)
    app.include_router(routes_finance.router)
    app.include_router(routes_habits.router)
    app.include_router(routes_nutrition.router)
    app.include_router(routes_debts.router)
    app.include_router(routes_admin.router)

    if WEBAPP_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEBAPP_DIR)), name="static")

        @app.get("/", include_in_schema=False)
        async def index() -> FileResponse:
            return FileResponse(WEBAPP_DIR / "index.html")

    return app


async def _retry(
    action: Callable[[], Awaitable[None]], attempts: int = 4, delay: float = 3.0
) -> None:
    """Повторить сетевой вызов Telegram при транзиентных ошибках (reset/timeout)."""
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            await action()
            return
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < attempts:
                await asyncio.sleep(delay)
    assert last is not None
    raise last


async def _configure_webapp(bot: Bot, url: str) -> None:
    """Установить кнопку меню Mini App (если задан https-адрес)."""
    if not url or not url.startswith("https://"):
        return
    from aiogram.types import MenuButtonWebApp, WebAppInfo

    async def _set() -> None:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="📊 Дашборд", web_app=WebAppInfo(url=url))
        )

    try:
        await _retry(_set)
        logger.info("Кнопка меню установлена: %s", url)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось установить кнопку меню: %s", exc)


def _app_version() -> str:
    """Текущая версия приложения из файла VERSION."""
    try:
        return (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "?"


async def _notify_startup(bot: Bot, webapp_url: str) -> None:
    """Отправить администратору приветствие при запуске/перезапуске.

    После обновления приходит то же приветствие, что и по команде ``/help``
    (``HELP_TEXT`` + клавиатура разделов), плюс заголовок с версией и кнопка дашборда.
    """
    admin_id = settings.admin_id
    if not admin_id:
        return
    header = f"🔄 <b>LOPS запущен</b> (v{_app_version()})"
    if webapp_url and webapp_url.startswith("https://"):
        header += f'\n📊 Mini App: <a href="{webapp_url}">открыть</a>'

    async def _send_header() -> None:
        # Снимаем возможную «залипшую» reply-клавиатуру у администратора.
        await bot.send_message(admin_id, header, reply_markup=ReplyKeyboardRemove())

    async def _send_help() -> None:
        # Приветствие и справка — тот же текст, что и по команде /help.
        await bot.send_message(
            admin_id, handlers.HELP_TEXT, reply_markup=keyboards.start_keyboard()
        )

    try:
        await _retry(_send_header)
        await _retry(_send_help)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось отправить стартовое сообщение: %s", exc)


async def main() -> None:
    setup_logging(settings.log_level)

    if not settings.bot_token:
        logger.error("BOT_TOKEN не задан. Заполните .env (см. .env.example).")
        raise SystemExit(1)

    await init_database()
    await access.ensure_seeded()

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    runtime.set_bot(bot)  # доступ к боту из REST-роутов (напр. отправка отчёта в чат)
    dispatcher = Dispatcher()
    dispatcher.include_router(handlers.router)

    @dispatcher.errors()
    async def _on_error(event: ErrorEvent) -> bool:  # noqa: ANN001
        logger.exception("Ошибка обработки апдейта: %s", event.exception)
        await error_reporter.report_error("bot", event.exception)
        return True

    # Кнопка меню (слева от поля ввода) открывает Mini App.
    # Telegram не поддерживает картинку-иконку у кнопки меню — используем эмодзи в тексте.
    runtime.set_webapp_url(settings.webapp_url)
    await _configure_webapp(bot, settings.webapp_url)

    # cloudflared Quick Tunnel: публичный HTTPS-адрес без аккаунта Cloudflare.
    # URL меняется при каждом запуске, поэтому кнопку меню обновляем на лету.
    tunnel: QuickTunnel | None = None
    if settings.quick_tunnel_enabled:

        async def _publish_webapp(url: str) -> None:
            # Двухшаговая готовность (v0.25.2): 1) внутренние признаки — эдж-
            # соединение + локальный /health (публичная проба невозможна: ТСПУ
            # резалит trycloudflare с платы); 2) поддомен появился в DNS — CF
            # регистрирует его с задержкой до ~6 мин, раньше кнопка вела в
            # NXDOMAIN (ERR_NAME_NOT_RESOLVED у пользователя).
            ready = False
            for _ in range(10):
                if await tunnel_healthy_locally(settings.web_port):
                    ready = True
                    break
                await asyncio.sleep(2)
            if not ready:
                logger.warning("Туннель %s не готов (внутренние проверки) — публикую как есть", url)
            else:
                await wait_dns_ready(url)
            await _configure_webapp(bot, url)
            await _notify_startup(bot, url)

        async def _on_tunnel_url(url: str) -> None:
            runtime.set_webapp_url(url)  # сразу, чтобы /start отдавал актуальный адрес
            # Публикацию (ожидание + кнопка меню) делаем фоном, чтобы не блокировать
            # чтение stdout cloudflared.
            task = asyncio.create_task(_publish_webapp(url))
            _BG_TASKS.add(task)
            task.add_done_callback(_BG_TASKS.discard)

        tunnel = QuickTunnel(settings)
        await tunnel.start(_on_tunnel_url)
    else:
        await _notify_startup(bot, runtime.get_webapp_url(settings.webapp_url))

    scheduler = start_scheduler(bot)

    app = create_app()
    config = uvicorn.Config(
        app,
        host=settings.web_host,
        port=settings.web_port,
        log_level="warning",
        access_log=False,
        timeout_graceful_shutdown=5,
    )
    server = uvicorn.Server(config)

    logger.info(
        "LOPS запущен: web=%s:%s, webapp_url=%s, quick_tunnel=%s",
        settings.web_host,
        settings.web_port,
        runtime.get_webapp_url(settings.webapp_url) or "(не задан)",
        settings.quick_tunnel_enabled,
    )

    # Веб-сервер и polling работают параллельно в одном цикле событий.
    try:
        await asyncio.gather(
            server.serve(),
            dispatcher.start_polling(bot),
        )
    finally:
        if tunnel is not None:
            await tunnel.stop()
        scheduler.shutdown(wait=False)
        await bot.session.close()
        logger.info("LOPS остановлен")


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
