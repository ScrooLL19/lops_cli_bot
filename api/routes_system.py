"""Системные роутеры: health, версия, обновление по кнопке и клиентская диагностика."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from api.deps import get_admin_user
from core.config import BASE_DIR, get_settings
from core.logging import get_logger
from core.security import TelegramUser

logger = get_logger(__name__)
router = APIRouter(tags=["system"])
settings = get_settings()


def _read_version() -> str:
    version_file = BASE_DIR / "VERSION"
    try:
        return version_file.read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def _git(*args: str) -> str | None:
    """Выполнить git-команду в каталоге приложения (read-only)."""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(settings.app_dir),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if result.returncode != 0:
            return None
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": _read_version()}


@router.get("/api/system/version")
async def version() -> dict:
    return {
        "version": _read_version(),
        "commit": _git("rev-parse", "--short", "HEAD"),
        "branch": settings.git_branch,
        "self_update_enabled": settings.self_update_enabled,
    }


@router.post("/api/debug/client")
async def debug_client(request: Request) -> dict:
    """Приём клиентской диагностики Mini App (временно, для отладки initData)."""
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001
        body = await request.body()
        data = {"raw": body.decode(errors="ignore")[:500]}
    logger.warning("CLIENT_DEBUG %s", data)
    return {"ok": True}


@router.post("/api/system/update/check")
async def update_check(_: TelegramUser = Depends(get_admin_user)) -> dict:
    """Проверить наличие новой версии на GitHub (git fetch, без изменений)."""
    if not settings.self_update_enabled:
        raise HTTPException(status_code=400, detail="Автообновление отключено")

    current = _git("rev-parse", "HEAD")
    if current is None:
        raise HTTPException(status_code=400, detail="Каталог приложения не является git-репозиторием")

    _git("fetch", "origin", settings.git_branch, "--quiet")
    latest = _git("rev-parse", f"origin/{settings.git_branch}")
    has_update = bool(latest and latest != current)
    notes = None
    if has_update:
        notes = _git("log", "--oneline", "--no-decorate", f"HEAD..origin/{settings.git_branch}")

    return {
        "current": current[:7] if current else None,
        "latest": latest[:7] if latest else None,
        "has_update": has_update,
        "version": _read_version(),
        "notes": notes,
    }


@router.post("/api/system/update/apply")
async def update_apply(_: TelegramUser = Depends(get_admin_user)) -> dict:
    """Запустить обновление (detached), приложение перезапустится."""
    if not settings.self_update_enabled:
        raise HTTPException(status_code=400, detail="Автообновление отключено")
    if sys.platform == "win32":
        raise HTTPException(status_code=400, detail="Обновление доступно только на сервере (Linux)")

    script = Path(settings.app_dir) / "deploy" / "update.sh"
    if not script.exists():
        raise HTTPException(status_code=400, detail="Скрипт обновления не найден")

    try:
        subprocess.Popen(
            ["bash", str(script)],
            cwd=str(settings.app_dir),
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Не удалось запустить обновление: {exc}") from exc

    logger.info("Запущено обновление через %s", script)
    return {"started": True, "message": "Обновление запущено, приложение перезагрузится."}
