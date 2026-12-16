"""One transaction for a series of independent indoor ascents."""
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.models import Location, TrainingSession, User
from app.tool_service import _attempt


class GymRow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    grade: str = Field(min_length=1, max_length=30)
    reached_top: bool
    belay: Literal["lead", "top_rope", "auto_belay", "bouldering"] | None = None
    style: Literal["unknown", "flash", "onsight", "redpoint", "with_falls", "with_hangs", "not_reached"] = "unknown"
    falls: int | None = Field(None, ge=0, le=999)
    hangs: int | None = Field(None, ge=0, le=999)
    notes: str | None = Field(None, max_length=1000)


class GymBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[GymRow] = Field(min_length=1, max_length=30)


async def save_batch(session, uid, tid, batch):
    user = await session.get(User, uid)
    training = await session.scalar(select(TrainingSession).where(
        TrainingSession.id == tid, TrainingSession.user_id == uid
    ).options(selectinload(TrainingSession.sections)).with_for_update())
    if not training:
        raise HTTPException(404, "Тренировка не найдена")
    if training.status != "active" or training.environment != "indoor":
        raise HTTPException(409, "Нужна активная тренировка на скалодроме")
    area = await session.get(Location, training.primary_location_id) if training.primary_location_id else None
    ids = []
    for index, row in enumerate(batch.rows, 1):
        def reject(message):
            raise HTTPException(422, f"Строка {index}. {message}")

        if training.discipline == "bouldering":
            if row.belay not in (None, "bouldering"):
                reject("Для боулдеринга выберите «Без страховки».")
        elif not row.belay or (training.discipline == "rope" and row.belay == "bouldering"):
            reject("Укажите подходящую страховку.")
        if row.style in ("flash", "redpoint", "onsight") and (not row.reached_top or row.falls or row.hangs):
            reject("Чистый стиль требует финиша без срывов и зависаний.")
        if row.style == "not_reached" and row.reached_top:
            reject("Стиль «Не долез» противоречит финишу.")
        if (row.style == "with_falls" and row.falls == 0) or (row.style == "with_hangs" and row.hangs == 0):
            reject("Количество не соответствует стилю.")
        raw = row.model_dump(exclude_none=True, exclude={"reached_top"})
        raw["reachedTop"] = row.reached_top
        item = await _attempt(session, training, area, None, raw, force_test=user.test_mode_enabled)
        ids.append(item.id)
    return {"trainingId": tid, "attemptIds": ids}
