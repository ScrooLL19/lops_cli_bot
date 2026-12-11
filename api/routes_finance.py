"""REST-роутеры финансов и сводки дня."""

from __future__ import annotations

from datetime import date as date_type

from aiogram.types import BufferedInputFile
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from api.deps import get_current_user
from api.schemas import (
    CategoryIn,
    CategoryUpdate,
    RecurringIn,
    RecurringUpdate,
    TemplateIn,
    TransactionIn,
    rubles_to_cents,
)
from core import runtime
from core.database import get_db
from core.security import TelegramUser
from modules import finance, habits, nutrition

router = APIRouter(prefix="/api", tags=["finance"])


async def _ensure(user: TelegramUser) -> None:
    await get_db().ensure_user(user.id, user.username)


# --------------------------- Сводка дня ---------------------------


@router.get("/today")
async def today(
    date: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    today_str = await habits.local_date_str(user.id)
    selected = date or today_str
    is_today = selected == today_str
    nutrition_day = await nutrition.day_summary(user.id, selected)
    water = await nutrition.water_summary(user.id, selected)
    return {
        "date": selected,
        "is_today": is_today,
        "habits": await habits.checklist_for_date(user.id, date_type.fromisoformat(selected)),
        "budget": await finance.daily_budget(user.id),
        "spent_today": await finance.spending_for(user.id, selected),
        "nutrition": {
            "totals": nutrition_day["totals"],
            "targets": nutrition_day["targets"],
            "percent": nutrition_day["percent"],
        },
        "water": {
            "total_ml": water["total_ml"],
            "target_ml": water["target_ml"],
            "percent": water["percent"],
        },
        "recurring": await finance.upcoming_recurring(user.id, days=3) if is_today else [],
        "debts": await finance.upcoming_debts(user.id, days=7) if is_today else [],
    }


# --------------------------- Транзакции ---------------------------


@router.get("/transactions")
async def list_transactions(
    month: str | None = None,
    category_id: int | None = None,
    type: str | None = None,
    limit: int = Query(default=100, le=500),
    offset: int = 0,
    user: TelegramUser = Depends(get_current_user),
) -> list[dict]:
    await _ensure(user)
    return await finance.list_transactions(user.id, month, category_id, type, limit, offset)


@router.post("/transactions")
async def create_transaction(
    payload: TransactionIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    category_id = payload.category_id
    if category_id is None:
        category_id = await finance.resolve_category(user.id, payload.comment, payload.type)
    tx_id = await finance.add_transaction(
        user.id, payload.type, rubles_to_cents(payload.amount) or 0, category_id, payload.comment
    )
    return {"id": tx_id, "category_id": category_id}


@router.delete("/transactions/{transaction_id}")
async def delete_transaction(
    transaction_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    ok = await finance.soft_delete_transaction(user.id, transaction_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Операция не найдена")
    return {"ok": True}


@router.post("/transactions/{transaction_id}/repeat")
async def repeat_transaction(
    transaction_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    new_id = await finance.repeat_transaction(user.id, transaction_id)
    if new_id is None:
        raise HTTPException(status_code=404, detail="Операция не найдена")
    return {"id": new_id}


# --------------------------- Категории ---------------------------


@router.get("/categories")
async def list_categories(
    type: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> list[dict]:
    await _ensure(user)
    return await finance.get_categories(user.id, type=type)


@router.post("/categories")
async def create_category(
    payload: CategoryIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    category_id = await finance.create_category(
        user.id,
        payload.name,
        payload.type,
        payload.icon,
        rubles_to_cents(payload.monthly_limit),
        payload.keywords,
    )
    return {"id": category_id}


@router.patch("/categories/{category_id}")
async def update_category(
    category_id: int, payload: CategoryUpdate, user: TelegramUser = Depends(get_current_user)
) -> dict:
    data = payload.model_dump(exclude_unset=True)
    if "monthly_limit" in data:
        data["monthly_limit"] = rubles_to_cents(data["monthly_limit"])
    await finance.update_category(user.id, category_id, **data)
    return {"ok": True}


@router.delete("/categories/{category_id}")
async def archive_category(
    category_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await finance.archive_category(user.id, category_id)
    return {"ok": True}


# --------------------------- Аналитика ---------------------------


@router.get("/analytics/month")
async def analytics_month(
    month: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    return {
        "totals": await finance.month_totals(user.id, month),
        "by_category": await finance.spending_by_category(user.id, month),
        "limits": await finance.check_limits(user.id, month),
    }


@router.get("/analytics/forecast")
async def analytics_forecast(
    month: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    return await finance.forecast(user.id, month)


@router.get("/analytics/trend")
async def analytics_trend(
    months: int = Query(default=6, le=24), user: TelegramUser = Depends(get_current_user)
) -> list[dict]:
    return await finance.trend(user.id, months)


@router.get("/export/xlsx")
async def export_xlsx(
    month: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> Response:
    content = await finance.build_month_xlsx(user.id, month)
    filename = f"lops_report_{month or 'current'}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/export/xlsx/send")
async def export_xlsx_send(
    month: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    """Отправить отчёт за месяц в чат с ботом (работает внутри WebView Mini App)."""
    bot = runtime.get_bot()
    if bot is None:
        raise HTTPException(status_code=503, detail="Бот недоступен, попробуйте позже")
    content = await finance.build_month_xlsx(user.id, month)
    filename = f"lops_report_{month or 'current'}.xlsx"
    document = BufferedInputFile(content, filename=filename)
    await bot.send_document(user.id, document, caption="📊 Отчёт LOPS за месяц")
    return {"ok": True}


# --------------------------- Регулярные платежи ---------------------------


@router.get("/recurring")
async def list_recurring(user: TelegramUser = Depends(get_current_user)) -> list[dict]:
    await _ensure(user)
    return await finance.get_recurring(user.id, active_only=False)


@router.post("/recurring")
async def create_recurring(
    payload: RecurringIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    recurring_id = await finance.create_recurring(
        user.id,
        payload.title,
        rubles_to_cents(payload.amount) or 0,
        payload.category_id,
        payload.day_of_month,
        payload.remind_days_before,
        payload.type,
    )
    return {"id": recurring_id}


@router.patch("/recurring/{recurring_id}")
async def update_recurring(
    recurring_id: int, payload: RecurringUpdate, user: TelegramUser = Depends(get_current_user)
) -> dict:
    data = payload.model_dump(exclude_unset=True)
    if "amount" in data:
        data["amount"] = rubles_to_cents(data["amount"])
    await finance.update_recurring(user.id, recurring_id, **data)
    return {"ok": True}


@router.delete("/recurring/{recurring_id}")
async def delete_recurring(
    recurring_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await finance.delete_recurring(user.id, recurring_id)
    return {"ok": True}


@router.post("/recurring/{recurring_id}/pay")
async def pay_recurring(
    recurring_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    tx_id = await finance.mark_recurring_paid(user.id, recurring_id)
    if tx_id is None:
        raise HTTPException(status_code=404, detail="Платёж не найден")
    return {"transaction_id": tx_id}


# --------------------------- Быстрые шаблоны ---------------------------


@router.get("/templates")
async def list_templates(user: TelegramUser = Depends(get_current_user)) -> list[dict]:
    await _ensure(user)
    return await finance.get_templates(user.id)


@router.post("/templates")
async def create_template(
    payload: TemplateIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    template_id = await finance.create_template(
        user.id, payload.title, rubles_to_cents(payload.amount) or 0, payload.category_id, payload.icon
    )
    return {"id": template_id}


@router.delete("/templates/{template_id}")
async def delete_template(
    template_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await finance.delete_template(user.id, template_id)
    return {"ok": True}
