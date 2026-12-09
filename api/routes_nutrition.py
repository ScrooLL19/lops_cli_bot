"""REST-роутеры питания (КБЖУ)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_current_user
from api.schemas import NutritionIn, NutritionTargetsIn
from core.database import get_db
from core.security import TelegramUser
from modules import nutrition

router = APIRouter(prefix="/api", tags=["nutrition"])


async def _ensure(user: TelegramUser) -> None:
    await get_db().ensure_user(user.id, user.username)


@router.get("/nutrition")
async def nutrition_day(
    date: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    return await nutrition.day_summary(user.id, date)


@router.post("/nutrition")
async def add_entry(
    payload: NutritionIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    entry_id = await nutrition.add_entry(
        user.id,
        payload.name,
        payload.calories,
        payload.protein,
        payload.fat,
        payload.carbs,
        weight=payload.weight,
        meal=payload.meal,
        log_date=payload.log_date,
    )
    return {"id": entry_id}


@router.delete("/nutrition/{entry_id}")
async def delete_entry(
    entry_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    if not await nutrition.delete_entry(user.id, entry_id):
        raise HTTPException(status_code=404, detail="Запись не найдена")
    return {"ok": True}


@router.get("/nutrition/targets")
async def get_targets(user: TelegramUser = Depends(get_current_user)) -> dict:
    await _ensure(user)
    return await nutrition.get_targets(user.id)


@router.patch("/nutrition/targets")
async def set_targets(
    payload: NutritionTargetsIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    await nutrition.set_targets(user.id, **payload.model_dump(exclude_unset=True))
    return {"ok": True}
