"""Optional deterministic Telegram photo/comment dialog."""
import base64
from app.config import get_settings
from fastapi import HTTPException
from app.public_models import DialogState
from app.training_memories import owned, add_photo
from app.attempt_management import dialog_set
from app.telegram_format import button, menu


def keyboard(tid):
    return [[button("Готово / Пропустить", "review:done")],
            [button("К тренировке", "tr:" + tid)]]


async def open_reflection(session, user, job, tid, reply):
    training = await owned(session, user.id, tid)
    if training.status != "completed":
        await reply(session, job, "Фотографии можно добавить после завершения тренировки.")
        return
    await dialog_set(session, user.id, "training_reflection", {"form": "training_reflection", "training_id": tid})
    await reply(session, job, "📷 Фото и впечатления\nОтправьте фотографии и общий комментарий к тренировке. "
        "Можно отправить несколько фото или альбом; подпись добавится к комментарию. "
        "До 20 фото, каждое до 12 МБ. Этот шаг можно пропустить.", keyboard(tid), suffix=":reflection")


async def handle(session, user, job, reply):
    command = job.payload["command"]
    dialog = await session.get(DialogState, user.id)
    reflection = dialog and dialog.data.get("form") == "training_reflection"
    if command.startswith("review:open:"):
        await open_reflection(session, user, job, command.removeprefix("review:open:"), reply)
        return True
    if command == "photo:unselected":
        await reply(session, job, "Откройте завершённую тренировку в журнале и нажмите «Фото и комментарий».")
        return True
    if job.payload.get("reflection_comment") and job.lane == "fast":
        training = await owned(session, user.id, job.payload["reflection_training_id"], True)
        combined = "\n".join(filter(None, (training.notes, command.strip())))
        if len(combined) > 10000:
            await reply(session, job, "Комментарий длиннее 10 000 символов. Сократите текст.")
        else:
            training.notes = combined
            training.version += 1
            await reply(session, job, "Комментарий добавлен.", [[button("Фото и комментарий", "review:open:"+training.id)]])
        return True
    if command == "review:done" or (command == "/cancel" and reflection):
        if reflection:
            await session.delete(dialog)
        await reply(session, job, "Готово. Сохранённые фото и комментарий доступны в журнале.", menu(False))
        return True
    # Other commands leave this dialog, so their free-text responses are not mistaken for comments.
    if reflection and (job.payload.get("callback_message_id") or command.startswith("/") or command in ("journal", "profile", "training:start", "training:finish", "stats:menu")):
        await session.delete(dialog)
        await session.flush()
        return False
    return False


async def complete_photo(session, user, job, encoded, reply):
    if not user or user.status != "active":
        raise HTTPException(403, "Access revoked")
    tid = job.payload.get("reflection_training_id")
    if not tid or not job.payload.get("photo"):
        raise HTTPException(422, "Photo job required")
    training = await owned(session, user.id, tid, True)
    try:
        raw = base64.b64decode(encoded or "", validate=True)
        # A savepoint keeps transient storage failure from discarding the job lease.
        await add_photo(session, user.id, tid, raw, "telegram:" + job.id)
    except HTTPException as exc:
        if exc.status_code >= 500 and get_settings().s3_enabled:
            raise
        await reply(session, job, str(exc.detail), [[button("Фото и комментарий", "review:open:"+tid)]])
    except ValueError:
        raise HTTPException(422, "Invalid photo encoding") from None
    else:
        caption = job.payload.get("caption", "").strip()
        if caption:
            combined = "\n".join(filter(None, (training.notes, caption)))
            training.notes = combined[:10000]
            training.version += 1
        await reply(session, job, "Фотография сохранена." + (" Подпись добавлена к комментарию." if caption else ""),
                    [[button("Фото и комментарий", "review:open:"+tid)], [button("К тренировке", "tr:"+tid)]])
    job.status, job.worker_id, job.lease_until = "succeeded", None, None
