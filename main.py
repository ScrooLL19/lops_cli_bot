"""Точка входа LOPS: FastAPI (Mini App + REST) + aiogram (polling) + APScheduler в одном процессе."""

from __future__ import annotations

import asyncio
import contextlib

import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent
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
from bot import handlers
from core import access, error_reporter, runtime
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
    if settings.webapp_url.startswith("https://"):
        try:
            from aiogram.types import MenuButtonWebApp, WebAppInfo

            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="📊 Дашборд", web_app=WebAppInfo(url=settings.webapp_url)
                )
            )
            logger.info("Кнопка меню установлена: %s", settings.webapp_url)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось установить кнопку меню: %s", exc)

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

    # Веб-сервер и polling работают параллельно в одном цикле событий.
    try:
        await asyncio.gather(
            server.serve(),
            dispatcher.start_polling(bot),
        )
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()
        logger.info("LOPS остановлен")


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
