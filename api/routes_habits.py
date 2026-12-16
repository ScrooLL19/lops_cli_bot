"""REST-роутеры привычек."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from api.deps import get_current_user
from api.schemas import HabitIn, HabitLogIn, HabitStepIn, HabitUpdate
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
    for habit in await habits.get_habits(user.id, kinds=(habits.KIND_HABIT,)):
        habit["streak"] = await habits.compute_streak(user.id, habit)
        habit["spare"] = await habits.spare_status(user.id, habit)
        progress = await habits.weekly_progress(user.id, habit)
        if progress is not None:
            habit["week_done"], habit["week_target"] = progress
        result.append(habit)
    return result


@router.get("/habits/{habit_id}/spares")
async def habit_spares(habit_id: int, user: TelegramUser = Depends(get_current_user)) -> dict:
    """Запасные дни привычки: заработано/доступно/прогресс до следующего."""
    habit = await habits.get_habit(user.id, habit_id)
    if habit is None:
        raise HTTPException(status_code=404, detail="Привычка не найдена")
    return await habits.spare_status(user.id, habit)


@router.get("/habits/templates")
async def habit_templates(_: TelegramUser = Depends(get_current_user)) -> list[dict]:
    return habits.HABIT_TEMPLATES


@router.get("/tasks")
async def list_tasks(user: TelegramUser = Depends(get_current_user)) -> list[dict]:
    """Разовые и периодические задачи (без привычек) — для экрана управления.

    Каждой разовой задаче добавляются поля ``is_done`` / ``is_overdue`` /
    ``days_overdue`` — фронт по ним раскладывает задачи на активные и «Архив».
    """
    await _ensure(user)
    items = await habits.get_habits(
        user.id, kinds=(habits.KIND_RECURRING_TASK, habits.KIND_TASK)
    )
    for item in items:
        item.update(await habits.task_closure(user.id, item))
    return items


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
        payload.part_of_day,
        payload.kind,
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


@router.delete("/habits/{habit_id}/log")
async def clear_habit_log(
    habit_id: int,
    log_date: str | None = None,
    user: TelegramUser = Depends(get_current_user),
) -> dict:
    """Снять отметку привычки за дату (по умолчанию — сегодня)."""
    date_str = log_date or await habits.local_date_str(user.id)
    try:
        await habits.clear_log(user.id, habit_id, date_str)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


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
