"""REST-роутеры привычек и рутин."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_current_user
from api.schemas import HabitIn, HabitLogIn, HabitStepIn, HabitUpdate, RoutineIn
from core.database import get_db
from core.security import TelegramUser
from modules import habits

router = APIRouter(prefix="/api", tags=["habits"])


async def _ensure(user: TelegramUser) -> None:
    await get_db().ensure_user(user.id, user.username)


@router.get("/habits")
async def list_habits(user: TelegramUser = Depends(get_current_user)) -> list[dict]:
    await _ensure(user)
    result = []
    for habit in await habits.get_habits(user.id):
        habit["streak"] = await habits.compute_streak(user.id, habit)
        result.append(habit)
    return result


@router.get("/habits/templates")
async def habit_templates(_: TelegramUser = Depends(get_current_user)) -> list[dict]:
    return habits.HABIT_TEMPLATES


@router.post("/habits")
async def create_habit(payload: HabitIn, user: TelegramUser = Depends(get_current_user)) -> dict:
    await _ensure(user)
    habit_id = await habits.create_habit(
        user.id,
        payload.title,
        payload.icon,
        payload.habit_type,
        payload.target_value,
        payload.step_value,
        payload.min_value,
        payload.unit,
        payload.schedule_type,
        payload.schedule_value,
        payload.remind_times,
    )
    return {"id": habit_id}


@router.patch("/habits/{habit_id}")
async def update_habit(
    habit_id: int, payload: HabitUpdate, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await habits.update_habit(user.id, habit_id, **payload.model_dump(exclude_unset=True))
    return {"ok": True}


@router.delete("/habits/{habit_id}")
async def archive_habit(habit_id: int, user: TelegramUser = Depends(get_current_user)) -> dict:
    await habits.archive_habit(user.id, habit_id)
    return {"ok": True}


@router.post("/habits/{habit_id}/log")
async def log_habit(
    habit_id: int, payload: HabitLogIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    log_date = payload.log_date or await habits.local_date_str(user.id)
    log = await habits.log_habit(
        user.id, habit_id, log_date, payload.status, payload.value, payload.note
    )
    return log


@router.post("/habits/{habit_id}/step")
async def step_habit(
    habit_id: int, payload: HabitStepIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    return await habits.increment_habit(user.id, habit_id, payload.step, payload.log_date)


@router.get("/habits/heatmap")
async def heatmap(
    habit_id: int, month: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    try:
        return await habits.heatmap(user.id, habit_id, month)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/habits/calendar")
async def calendar(
    month: str | None = None, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    return await habits.month_calendar(user.id, month)


# --------------------------- Рутины ---------------------------


@router.get("/routines")
async def list_routines(user: TelegramUser = Depends(get_current_user)) -> list[dict]:
    await _ensure(user)
    return await habits.get_routines(user.id)


@router.post("/routines")
async def create_routine(
    payload: RoutineIn, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await _ensure(user)
    routine_id = await habits.create_routine(user.id, payload.title, payload.habit_ids)
    return {"id": routine_id}


@router.delete("/routines/{routine_id}")
async def delete_routine(
    routine_id: int, user: TelegramUser = Depends(get_current_user)
) -> dict:
    await habits.delete_routine(user.id, routine_id)
    return {"ok": True}
