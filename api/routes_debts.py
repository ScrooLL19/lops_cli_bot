"""REST-роутеры учёта долгов."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_current_user
from api.schemas import DebtIn, DebtUpdate, rubles_to_cents
from core.database import get_db
from core.security import TelegramUser
from modules import finance

router = APIRouter(prefix="/api", tags=["debts"])


async def _ensure(user: TelegramUser) -> None:
    await get_db().ensure_user(user.id, user.username)


@router.get("/debts")
async def list_debts(
    status: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    return {
        "items": await finance.get_debts(user.id, status),
        "summary": await finance.debts_summary(user.id),
    }


@router.post("/debts")
async def create_debt(
    payload: DebtIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    debt_id = await finance.create_debt(
        user.id,
        payload.counterparty,
        rubles_to_cents(payload.amount) or 0,
        payload.direction,
        payload.due_date,
        payload.note,
    )
    return {"id": debt_id}


@router.patch("/debts/{debt_id}")
async def update_debt(
    debt_id: int, payload: DebtUpdate, user: TelegramUser = Depends(get_current_user)
) -> dict:
    data = payload.model_dump(exclude_unset=True)
    if data.get("amount") is not None:
        data["amount"] = rubles_to_cents(data["amount"])
    await finance.update_debt(user.id, debt_id, **data)
    return {"ok": True}


@router.delete("/debts/{debt_id}")
async def delete_debt(
    debt_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await finance.delete_debt(user.id, debt_id)
    return {"ok": True}


@router.post("/debts/{debt_id}/settle")
async def settle_debt(
    debt_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    if not await finance.settle_debt(user.id, debt_id):
        raise HTTPException(status_code=404, detail="Долг не найден")
    return {"ok": True}
