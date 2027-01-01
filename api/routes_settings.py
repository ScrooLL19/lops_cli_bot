"""REST-роутеры профиля и настроек пользователя."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.deps import get_current_user
from api.schemas import SettingsIn, rubles_to_cents
from core.config import get_settings
from core.database import get_db
from core.security import TelegramUser

router = APIRouter(prefix="/api", tags=["settings"])


@router.get("/me")
async def me(user: TelegramUser = Depends(get_current_user)) -> dict:
    db = get_db()
    row = await db.ensure_user(user.id, user.username)
    admin_id = get_settings().admin_id
    return {
        "user_id": row["user_id"],
        "username": row["username"],
        "monthly_budget": row["monthly_budget"],
        "timezone": row["timezone"],
        "morning_time": row["morning_time"],
        "evening_time": row["evening_time"],
        "finance_enabled": bool(row["finance_enabled"]),
        "is_admin": admin_id is not None and user.id == admin_id,
    }


@router.patch("/settings")
async def update_settings(
    payload: SettingsIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    db = get_db()
    await db.ensure_user(user.id, user.username)
    data = payload.model_dump(exclude_unset=True)
    if "monthly_budget" in data:
        data["monthly_budget"] = rubles_to_cents(data["monthly_budget"])
    if data:
        assignments = ", ".join(f"{key} = ?" for key in data)
        await db.execute(
            f"UPDATE users SET {assignments} WHERE user_id = ?",
            list(data.values()) + [user.id],
        )
    return {"ok": True}
