"""Системные роутеры: health и версия."""

from __future__ import annotations

import subprocess

from fastapi import APIRouter

from core.config import BASE_DIR, get_settings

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
    }
