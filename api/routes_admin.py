"""REST-роутеры управления доступом (только для администратора)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_admin_user
from api.schemas import AdminUserIn
from core import access
from core.config import get_settings
from core.security import TelegramUser

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/users")
async def list_users(_: TelegramUser = Depends(get_admin_user)) -> dict:
    return {
        "users": await access.list_users(),
        "requests": await access.list_requests(),
        "requests_enabled": get_settings().access_requests_enabled,
    }


@router.post("/users")
async def add_user(
    payload: AdminUserIn, admin: TelegramUser = Depends(get_admin_user)
) -> dict:
    if payload.user_id is None and not (payload.username or "").strip():
        raise HTTPException(status_code=400, detail="Укажите user_id или username")
    entry_id = await access.add_user(payload.user_id, payload.username, admin.id)
    return {"id": entry_id}


@router.delete("/users/{entry_id}")
async def remove_user(entry_id: int, _: TelegramUser = Depends(get_admin_user)) -> dict:
    entry = await access.get_user(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    admin_id = get_settings().admin_id
    if admin_id is not None and entry.get("user_id") is not None and int(entry["user_id"]) == admin_id:
        raise HTTPException(status_code=400, detail="Нельзя удалить администратора")
    await access.remove_user(entry_id)
    return {"ok": True}


@router.post("/requests/{user_id}/approve")
async def approve_request(
    user_id: int, admin: TelegramUser = Depends(get_admin_user)
) -> dict:
    req = next(
        (r for r in await access.list_requests() if int(r["user_id"]) == user_id), None
    )
    entry_id = await access.add_user(user_id, req["username"] if req else None, admin.id)
    await access.clear_request(user_id, "approved")
    return {"id": entry_id}


@router.post("/requests/{user_id}/reject")
async def reject_request(
    user_id: int, _: TelegramUser = Depends(get_admin_user)
) -> dict:
    await access.clear_request(user_id, "rejected")
    return {"ok": True}
