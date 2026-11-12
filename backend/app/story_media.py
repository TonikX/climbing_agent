"""Short-lived delivery of a story image through the existing Telegram outbox."""
import asyncio
import hashlib
import hmac
from io import BytesIO
import re
from time import time
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from PIL import Image

from app.config import get_settings
from app.db import set_user_context
from app.idempotency import run_mutation
from app.models import new_id
from app.photo_storage import PREFIX, get_store
from app.public_models import Outbox
from app.training_memories import Control, Uid, completed_trainings
from app.web_auth import web_origin

MAX_STORY_BYTES = 2 * 1024 * 1024
STORY_LIFETIME = 30 * 60
STORY_PREFIX = PREFIX + "story-exports/"
TOKEN = re.compile(r"([0-9]{1,12}\.[a-f0-9]{32})\.([a-f0-9]{64})")
router = APIRouter(prefix="/api/v1/trainings", tags=["training media"])


def signature(identity: str) -> str:
    secret = get_settings().internal_api_key.get_secret_value().encode()
    return hmac.new(secret, f"telegram-story:{identity}".encode(), hashlib.sha256).hexdigest()


def story_key(token: str) -> str:
    match = TOKEN.fullmatch(token)
    if not match:
        raise HTTPException(404, "Ссылка на сторис недействительна")
    identity, supplied = match.groups()
    expires, story_id = identity.split(".")
    if not hmac.compare_digest(signature(identity), supplied) or int(expires) <= time():
        raise HTTPException(404, "Срок действия ссылки истёк")
    return STORY_PREFIX + story_id + ".jpg"


def normalize_story(raw: bytes) -> bytes:
    try:
        with Image.open(BytesIO(raw)) as source:
            if source.format != "JPEG" or source.size != (1080, 1920):
                raise ValueError("Invalid story image")
            out = BytesIO()
            source.convert("RGB").save(out, "JPEG", quality=88)
            return out.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(422, "Нужна картинка JPEG размером 1080 × 1920") from None


@router.post("/{tid}/telegram-stories", status_code=202)
async def enqueue_story(tid: str, request: Request, session: Control, uid: Uid,
                        key: Annotated[str, Header(alias="Idempotency-Key")],
                        additional_training_id: Annotated[list[str] | None, Query()] = None):
    from app.public_api import own_telegram_id

    ids = list(dict.fromkeys([tid, *(additional_training_id or [])]))
    if len(ids) > 10 or any(len(item) > 100 for item in ids):
        raise HTTPException(422, "Можно выбрать до 10 тренировок")
    origin = web_origin()
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_STORY_BYTES:
            raise HTTPException(413, "Файл сторис больше 2 МБ")
        raw.extend(chunk)
    await set_user_context(session, uid)

    async def enqueue():
        await completed_trainings(session, uid, ids)
        chat_id = await own_telegram_id(session, uid)
        image = await asyncio.to_thread(normalize_story, bytes(raw))
        identity = f"{int(time()) + STORY_LIFETIME}.{uuid4().hex}"
        token = f"{identity}.{signature(identity)}"
        try:
            await asyncio.to_thread(get_store().put, story_key(token), image)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(503, "Не удалось подготовить сторис для Telegram") from None
        delivery_id = new_id("story")
        launch = f"{origin}/telegram-story.html?story={token}"
        session.add(Outbox(user_id=uid, chat_id=chat_id, dedupe_key=f"{delivery_id}:0", payload={
            "training_id": tid, "post_delivery_id": delivery_id, "photo_ids": [],
            "text": "Сторис тренировки готова. Откройте редактор в течение 30 минут.",
            "reply_markup": {"inline_keyboard": [[{"text": "Открыть редактор сторис", "web_app": {"url": launch}}]]},
        }))
        return {"delivery_id": delivery_id}

    return await run_mutation(session, uid, f"telegram-story:{tid}", key,
                              {"training_ids": ids, "sha256": hashlib.sha256(raw).hexdigest()}, enqueue, status=202)


@router.get("/story-media/{token}")
async def read_story_image(token: str):
    key = story_key(token)
    try:
        data = await asyncio.to_thread(get_store().get, key)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Изображение временно недоступно") from None
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store",
                                                           "X-Content-Type-Options": "nosniff"})
