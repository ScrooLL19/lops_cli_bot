"""Точка входа LOPS: FastAPI (Mini App + REST) + aiogram (polling) + APScheduler в одном процессе."""

from __future__ import annotations

import asyncio
import contextlib

import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from api import routes_finance, routes_habits, routes_settings, routes_system
from bot import handlers
from core.config import BASE_DIR, get_settings
from core.database import init_database
from core.logging import get_logger, setup_logging
from core.scheduler import start_scheduler

settings = get_settings()
logger = get_logger(__name__)
WEBAPP_DIR = BASE_DIR / "webapp"


def create_app() -> FastAPI:
    """Собрать FastAPI-приложение: системные и доменные роутеры + статика Mini App."""
    app = FastAPI(title="LOPS API", version="1.0.0", docs_url=None, redoc_url=None)

    app.include_router(routes_system.router)
    app.include_router(routes_settings.router)
    app.include_router(routes_finance.router)
    app.include_router(routes_habits.router)

    if WEBAPP_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEBAPP_DIR)), name="static")

        @app.get("/", include_in_schema=False)
        async def index() -> FileResponse:
            return FileResponse(WEBAPP_DIR / "index.html")

    return app


async def main() -> None:
    setup_logging(settings.log_level)

    if not settings.bot_token:
        logger.error("BOT_TOKEN не задан. Заполните .env (см. .env.example).")
        raise SystemExit(1)

    await init_database()

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = Dispatcher()
    dispatcher.include_router(handlers.router)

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
        "LOPS запущен: web=%s:%s, webapp_url=%s",
        settings.web_host,
        settings.web_port,
        settings.webapp_url or "(не задан)",
    )

    # Веб-сервер и polling — отдельные задачи.
    # Сигналы (SIGTERM/SIGINT) обрабатывает aiogram; uvicorn их не перехватывает,
    # чтобы остановка по systemd завершалась быстро и без зависаний.
    server.install_signal_handlers = lambda: None  # type: ignore[assignment]
    polling_task = asyncio.create_task(dispatcher.start_polling(bot))
    server_task = asyncio.create_task(server.serve())

    try:
        await asyncio.wait(
            {polling_task, server_task}, return_when=asyncio.FIRST_COMPLETED
        )
    finally:
        for task in (polling_task, server_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(polling_task, server_task, return_exceptions=True)
        scheduler.shutdown(wait=False)
        await bot.session.close()
        logger.info("LOPS остановлен")


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
