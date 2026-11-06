"""Owner-only training reflection and photo API. No LLM calls."""
import asyncio
import hashlib
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.models import TrainingSession, TrainingPhoto, User, new_id
from app.photo_storage import get_store, prepare_photo, MAX_UPLOAD_BYTES, MAX_PHOTOS, MAX_USER_BYTES, PREFIX
from app.security import current_user_id

router = APIRouter(prefix="/api/v1/trainings", tags=["training media"])
Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
Uid = Annotated[str, Depends(current_user_id)]


async def owned(session, uid, tid, lock=False):
    if lock:
        await session.scalar(select(User).where(User.id == uid).with_for_update())
    query = select(TrainingSession).where(TrainingSession.id == tid, TrainingSession.user_id == uid)
    training = await session.scalar(query.with_for_update() if lock else query)
    if not training:
        raise HTTPException(404, "Тренировка не найдена")
    return training


def photo_dto(photo):
    base = f"/api/v1/trainings/{photo.training_id}/photos/{photo.id}/image"
    return {"id": photo.id, "image_url": base, "thumbnail_url": base + "?thumbnail=true",
            "width": photo.width, "height": photo.height}


async def memories(session, training):
    photos = (await session.scalars(select(TrainingPhoto).where(TrainingPhoto.training_id == training.id,
        TrainingPhoto.user_id == training.user_id).order_by(TrainingPhoto.created_at, TrainingPhoto.id))).all()
    return {"training_id": training.id, "version": training.version, "comment": training.notes or "",
            "photos": [photo_dto(p) for p in photos], "uploads_enabled": get_settings().s3_enabled,
            "max_photos": MAX_PHOTOS, "max_upload_bytes": MAX_UPLOAD_BYTES}


class CommentPatch(BaseModel):
    expected_version: int = Field(ge=1)
    comment: str = Field(max_length=10000)


@router.get("/{tid}/memories")
async def read_memories(tid: str, session: Session, uid: Uid):
    return await memories(session, await owned(session, uid, tid))


@router.patch("/{tid}/memories")
async def update_memories(tid: str, command: CommentPatch, session: Session, uid: Uid):
    training = await owned(session, uid, tid, True)
    if training.version != command.expected_version:
        raise HTTPException(409, "Тренировка изменилась. Обновите страницу")
    training.notes = command.comment.strip() or None
    training.version += 1
    await session.flush()
    return await memories(session, training)


async def add_photo(session, uid, tid, raw, key, *, allow_active=False):
    training = await owned(session, uid, tid, True)
    if training.status != "completed" and not (allow_active and training.status == "active"):
        raise HTTPException(409, "Сначала завершите тренировку")
    if not key or len(key) > 200:
        raise HTTPException(422, "Нужен Idempotency-Key длиной до 200 символов")
    digest = hashlib.sha256(raw).hexdigest()
    existing = await session.scalar(select(TrainingPhoto).where(TrainingPhoto.user_id == uid,
        TrainingPhoto.training_id == tid, TrainingPhoto.source_key == key))
    if existing:
        if existing.source_sha256 != digest:
            raise HTTPException(409, "Ключ загрузки уже использован для другой фотографии")
        return photo_dto(existing)
    count = await session.scalar(select(func.count()).select_from(TrainingPhoto).where(TrainingPhoto.training_id == tid))
    if count >= MAX_PHOTOS:
        raise HTTPException(409, "Не больше 20 фотографий на тренировку")
    store = get_store()
    image = await asyncio.to_thread(prepare_photo, raw)
    size = len(image.full) + len(image.thumbnail)
    used = await session.scalar(select(func.coalesce(func.sum(TrainingPhoto.size_bytes), 0)).where(TrainingPhoto.user_id == uid))
    if used + size > MAX_USER_BYTES:
        raise HTTPException(413, "Достигнут лимит фотографий: 1 ГБ")
    pid = new_id("photo")
    prefix = f"{PREFIX}{uid}/{tid}/{pid}/"
    try:
        await asyncio.to_thread(store.put, prefix + "image.jpg", image.full)
        await asyncio.to_thread(store.put, prefix + "thumb.jpg", image.thumbnail)
    except Exception:
        # Unreferenced objects are swept after a safety window by media_cleanup.
        raise HTTPException(503, "Не удалось загрузить фотографию. Повторите позже") from None
    photo = TrainingPhoto(id=pid, user_id=uid, training_id=tid, source_key=key, source_sha256=digest,
        object_key=prefix+"image.jpg", thumbnail_key=prefix+"thumb.jpg", size_bytes=size,
        width=image.width, height=image.height)
    session.add(photo)
    await session.flush()
    return photo_dto(photo)


@router.post("/{tid}/photos", status_code=201)
async def upload_photo(tid: str, request: Request, session: Session, uid: Uid,
                       key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    await owned(session, uid, tid)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Фотография больше 12 МБ")
        data.extend(chunk)
    return await add_photo(session, uid, tid, bytes(data), key, allow_active=True)


async def owned_photo(session, uid, tid, pid):
    await owned(session, uid, tid)
    photo = await session.scalar(select(TrainingPhoto).where(TrainingPhoto.id == pid,
        TrainingPhoto.user_id == uid, TrainingPhoto.training_id == tid))
    if not photo:
        raise HTTPException(404, "Фотография не найдена")
    return photo


@router.get("/{tid}/photos/{pid}/image")
async def read_photo(tid: str, pid: str, session: Session, uid: Uid, thumbnail: bool = False):
    photo = await owned_photo(session, uid, tid, pid)
    try:
        data = await asyncio.to_thread(get_store().get, photo.thumbnail_key if thumbnail else photo.object_key)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Фотография временно недоступна") from None
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store",
                                                           "X-Content-Type-Options": "nosniff"})


@router.delete("/{tid}/photos/{pid}", status_code=204)
async def delete_photo(tid: str, pid: str, session: Session, uid: Uid):
    await owned(session, uid, tid, True)
    photo = await owned_photo(session, uid, tid, pid)
    await session.delete(photo)
    return Response(status_code=204)
