"""Owner-only training reflection, photo storage and opt-in post generation."""
import asyncio
import hashlib
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_control_session, get_session, set_user_context
from app.idempotency import run_mutation
from app.models import TrainingSession, TrainingPhoto, User, new_id
from app.photo_storage import get_store, prepare_photo, MAX_UPLOAD_BYTES, MAX_PHOTOS, MAX_USER_BYTES, PREFIX
from app.security import current_user_id
from app.training_post_ai import generate_caption, post_facts
from app.public_models import Outbox

router = APIRouter(prefix="/api/v1/trainings", tags=["training media"])
Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
Control = Annotated[AsyncSession, Depends(get_control_session, scope="function")]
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


async def selected_photos(session, uid, training_ids, photo_ids):
    ids = list(dict.fromkeys(photo_ids))
    if not ids:
        return []
    photos = (await session.scalars(select(TrainingPhoto).where(
        TrainingPhoto.user_id == uid, TrainingPhoto.training_id.in_(training_ids), TrainingPhoto.id.in_(ids),
    ))).all()
    by_id = {photo.id: photo for photo in photos}
    if len(by_id) != len(ids):
        raise HTTPException(404, "Фотография не найдена")
    return [by_id[photo_id] for photo_id in ids]


class PostTrainings(BaseModel):
    additional_training_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=9,
    )


async def completed_trainings(session, uid, training_ids):
    rows = (await session.scalars(select(TrainingSession).where(
        TrainingSession.user_id == uid, TrainingSession.id.in_(training_ids),
    ))).all()
    if len(rows) != len(training_ids):
        raise HTTPException(404, "Тренировка не найдена")
    if any(training.status != "completed" for training in rows):
        raise HTTPException(409, "Сначала завершите тренировку")
    return sorted(rows, key=lambda training: (training.local_date, training.id))


@router.post("/{tid}/post-suggestion")
async def suggest_post(tid: str, session: Session, uid: Uid, command: PostTrainings | None = None):
    training_ids = list(dict.fromkeys([tid, *(command.additional_training_ids if command else [])]))
    trainings = await completed_trainings(session, uid, training_ids)
    summaries = [await post_facts(session, training) for training in trainings]
    facts = summaries[0] if len(summaries) == 1 else {"trainings": summaries}
    return {"caption": await generate_caption(uid, facts)}


class TelegramPostRequest(PostTrainings):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    photo_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=MAX_PHOTOS,
    )


@router.post("/{tid}/telegram-posts", status_code=202)
async def enqueue_telegram_post(tid: str, command: TelegramPostRequest, session: Control, uid: Uid,
                                key: Annotated[str, Header(alias="Idempotency-Key")]):
    from app.public_api import own_telegram_id

    await set_user_context(session, uid)
    training_ids = list(dict.fromkeys([tid, *command.additional_training_ids]))

    async def enqueue():
        await completed_trainings(session, uid, training_ids)
        photos = await selected_photos(session, uid, training_ids, command.photo_ids)
        chat_id = await own_telegram_id(session, uid)
        delivery_id = new_id("post")
        ids = [photo.id for photo in photos]
        caption_fits = len(command.text.encode("utf-16-le")) // 2 <= 1024
        parts = []
        if not ids or not caption_fits:
            parts.append({"text": command.text, "photo_ids": []})
        for offset in range(0, len(ids), 10):
            parts.append({"text": command.text if offset == 0 and caption_fits else "",
                          "photo_ids": ids[offset:offset + 10]})
        scope = {"training_ids": training_ids} if len(training_ids) > 1 else {}
        for index, part in enumerate(parts):
            session.add(Outbox(user_id=uid, chat_id=chat_id, dedupe_key=f"{delivery_id}:{index}",
                               payload={**part, **scope, "post_delivery_id": delivery_id, "training_id": tid}))
        return {"delivery_id": delivery_id}

    return await run_mutation(session, uid, f"telegram-post:{tid}", key,
                              command.model_dump(exclude_unset=True) | {"photo_ids": command.photo_ids},
                              enqueue, status=202)


@router.get("/{tid}/telegram-posts/{delivery_id}")
async def telegram_post_status(tid: str, delivery_id: str, session: Control, uid: Uid):
    rows = (await session.execute(select(Outbox.status, Outbox.error_code).where(
        Outbox.user_id == uid, Outbox.payload["post_delivery_id"].astext == delivery_id,
        Outbox.payload["training_id"].astext == tid,
    ))).all()
    if not rows:
        raise HTTPException(404, "Отправка не найдена")
    if any(status in ("pending", "processing") for status, _ in rows):
        return {"status": "queued"}
    sent = sum(status == "succeeded" for status, _ in rows)
    if sent == len(rows):
        return {"status": "sent"}
    return {"status": "partial" if sent else "failed",
            "error": next((code for _, code in rows if code), None)}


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
