"""Pydantic-схемы запросов и ответов REST API LOPS."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# --------------------------- Финансы ---------------------------


class TransactionIn(BaseModel):
    type: Literal["expense", "income"] = "expense"
    amount: float = Field(gt=0, description="Сумма в рублях")
    comment: str = ""
    category_id: int | None = None


class CategoryIn(BaseModel):
    name: str
    type: Literal["expense", "income"] = "expense"
    icon: str = ""
    monthly_limit: float | None = None
    keywords: str = ""


class CategoryUpdate(BaseModel):
    name: str | None = None
    icon: str | None = None
    type: Literal["expense", "income"] | None = None
    monthly_limit: float | None = None
    keywords: str | None = None
    is_archived: int | None = None


class RecurringIn(BaseModel):
    title: str
    amount: float = Field(gt=0)
    category_id: int | None = None
    day_of_month: int = Field(ge=1, le=31)
    remind_days_before: int = Field(default=2, ge=0, le=30)
    type: Literal["expense", "income"] = "expense"


class RecurringUpdate(BaseModel):
    title: str | None = None
    amount: float | None = None
    category_id: int | None = None
    day_of_month: int | None = Field(default=None, ge=1, le=31)
    remind_days_before: int | None = None
    is_active: int | None = None
    type: Literal["expense", "income"] | None = None


class TemplateIn(BaseModel):
    title: str
    amount: float = Field(gt=0)
    category_id: int | None = None
    icon: str = ""


# --------------------------- Привычки ---------------------------


class HabitIn(BaseModel):
    title: str
    icon: str = ""
    kind: Literal["habit", "recurring_task", "task"] = "habit"
    auto_freeze: int = 0
    habit_type: Literal["boolean", "counter", "avoid"] = "boolean"
    target_value: int = 1
    step_value: int = 1
    min_value: int = 0
    unit: str = ""
    schedule_type: Literal["daily", "weekly_target", "monthly", "once"] = "daily"
    schedule_value: list[int] | int | str = Field(default_factory=lambda: list(range(7)))
    remind_times: list[str] = Field(default_factory=list)
    part_of_day: Literal["morning", "evening", "anytime"] = "anytime"


class HabitUpdate(BaseModel):
    title: str | None = None
    icon: str | None = None
    kind: Literal["habit", "recurring_task", "task"] | None = None
    auto_freeze: int | None = None
    habit_type: Literal["boolean", "counter", "avoid"] | None = None
    target_value: int | None = None
    step_value: int | None = None
    min_value: int | None = None
    unit: str | None = None
    schedule_type: Literal["daily", "weekly_target", "monthly", "once"] | None = None
    schedule_value: list[int] | int | str | None = None
    remind_times: list[str] | None = None
    part_of_day: Literal["morning", "evening", "anytime"] | None = None
    is_archived: int | None = None


class HabitLogIn(BaseModel):
    log_date: str | None = None
    status: Literal["done", "skipped", "frozen", "relapse"] = "done"
    value: int | None = None
    note: str = ""


class HabitStepIn(BaseModel):
    step: int | None = None
    log_date: str | None = None


# --------------------------- Настройки ---------------------------


class SettingsIn(BaseModel):
    monthly_budget: float | None = None
    timezone: str | None = None
    morning_time: str | None = None
    evening_time: str | None = None
    finance_enabled: bool | None = None


# --------------------------- Питание / КБЖУ ---------------------------


class NutritionIn(BaseModel):
    name: str
    meal: Literal["breakfast", "lunch", "dinner", "snack", "other"] = "other"
    weight: float = 0
    calories: float = 0
    protein: float = 0
    fat: float = 0
    carbs: float = 0
    log_date: str | None = None


class NutritionTargetsIn(BaseModel):
    calories: float | None = None
    protein: float | None = None
    fat: float | None = None
    carbs: float | None = None


class FoodProductIn(BaseModel):
    name: str
    calories: float = 0
    protein: float = 0
    fat: float = 0
    carbs: float = 0


class WaterIn(BaseModel):
    amount_ml: int
    log_date: str | None = None


class WaterTargetIn(BaseModel):
    amount_ml: int


class WeightIn(BaseModel):
    weight_kg: float
    log_date: str | None = None


# --------------------------- Долги ---------------------------


class DebtIn(BaseModel):
    counterparty: str
    amount: float = Field(gt=0, description="Сумма в рублях")
    direction: Literal["owed_to_me", "i_owe"] = "owed_to_me"
    due_date: str | None = None
    note: str = ""


class DebtUpdate(BaseModel):
    counterparty: str | None = None
    amount: float | None = Field(default=None, gt=0)
    direction: Literal["owed_to_me", "i_owe"] | None = None
    status: Literal["open", "closed"] | None = None
    due_date: str | None = None
    note: str | None = None


# --------------------------- Админ / доступ ---------------------------


class AdminUserIn(BaseModel):
    user_id: int | None = None
    username: str | None = None


def rubles_to_cents(value: float | None) -> int | None:
    """Перевести рубли в копейки (без float-погрешностей)."""
    if value is None:
        return None
    return int(round(value * 100))
