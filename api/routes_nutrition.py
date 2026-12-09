"""REST-роутеры питания (КБЖУ)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_current_user
from api.schemas import (
    FoodProductIn,
    NutritionIn,
    NutritionTargetsIn,
    WaterIn,
    WaterTargetIn,
    WeightIn,
)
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


# --------------------------- Справочник продуктов ---------------------------


@router.get("/nutrition/products")
async def list_products(
    q: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> list[dict]:
    await _ensure(user)
    return await nutrition.list_products(user.id, q)


@router.post("/nutrition/products")
async def create_product(
    payload: FoodProductIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    product_id = await nutrition.create_product(
        user.id, payload.name, payload.calories, payload.protein, payload.fat, payload.carbs
    )
    return {"id": product_id}


@router.delete("/nutrition/products/{product_id}")
async def delete_product(
    product_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    if not await nutrition.delete_product(user.id, product_id):
        raise HTTPException(status_code=404, detail="Продукт не найден")
    return {"ok": True}


# --------------------------- Учёт воды ---------------------------


@router.get("/nutrition/water")
async def water_day(
    date: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    return await nutrition.water_summary(user.id, date)


@router.post("/nutrition/water")
async def add_water(payload: WaterIn, user: TelegramUser = Depends(get_current_user)) -> dict:
    await _ensure(user)
    entry_id = await nutrition.add_water(user.id, payload.amount_ml, payload.log_date)
    return {"id": entry_id}


@router.delete("/nutrition/water/{entry_id}")
async def delete_water(entry_id: int, user: TelegramUser = Depends(get_current_user)) -> dict:
    if not await nutrition.delete_water(user.id, entry_id):
        raise HTTPException(status_code=404, detail="Запись не найдена")
    return {"ok": True}


@router.get("/nutrition/water/target")
async def get_water_target(user: TelegramUser = Depends(get_current_user)) -> dict:
    await _ensure(user)
    return await nutrition.get_water_target(user.id)


@router.patch("/nutrition/water/target")
async def set_water_target(
    payload: WaterTargetIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    await nutrition.set_water_target(user.id, payload.amount_ml)
    return {"ok": True}


# --------------------------- Дневник веса ---------------------------


@router.get("/nutrition/weight")
async def list_weight(user: TelegramUser = Depends(get_current_user)) -> dict:
    await _ensure(user)
    return {"items": await nutrition.list_weight(user.id)}


@router.post("/nutrition/weight")
async def set_weight(payload: WeightIn, user: TelegramUser = Depends(get_current_user)) -> dict:
    await _ensure(user)
    await nutrition.set_weight(user.id, payload.weight_kg, payload.log_date)
    return {"ok": True}


@router.delete("/nutrition/weight/{entry_id}")
async def delete_weight(entry_id: int, user: TelegramUser = Depends(get_current_user)) -> dict:
    if not await nutrition.delete_weight(user.id, entry_id):
        raise HTTPException(status_code=404, detail="Запись не найдена")
    return {"ok": True}


# --------------------------- Недельная сводка ---------------------------


@router.get("/nutrition/weekly")
async def weekly(days: int = 7, user: TelegramUser = Depends(get_current_user)) -> dict:
    await _ensure(user)
    return {"days": await nutrition.weekly_summary(user.id, days)}
