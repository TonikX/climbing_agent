from datetime import timedelta
import re
from fastapi import HTTPException
from pydantic import ValidationError
from app.attempt_management import dialog_set
from app.gym_batch import GymBatch, GymRow, save_batch
from app.jobs import now
from app.public_models import DialogState
from app.telegram_format import button
from app.tool_service import _active

BELAYS = {"нижняя": "lead", "верхняя": "top_rope", "авто": "auto_belay",
          "автостраховка": "auto_belay", "боулдеринг": "bouldering", "без страховки": "bouldering"}
STYLES = {"флэш": "flash", "флеш": "flash", "flash": "flash", "онсайт": "onsight", "onsight": "onsight",
          "редпоинт": "redpoint", "redpoint": "redpoint", "red point": "redpoint",
          "со срывом": "with_falls", "с зависанием": "with_hangs", "не долез": "not_reached", "-": "unknown"}
TOP = {"да": True, "нет": False, "долез": True, "не долез": False}


def parse(text, bouldering):
    lines = [line for line in text.splitlines() if line.strip()]
    if not 1 <= len(lines) <= 30:
        raise ValueError("Отправьте от 1 до 30 строк текстом.")
    rows = []
    for number, line in enumerate(lines, 1):
        fields = [v.strip().lower().replace("ё", "е") for v in re.split("[,;]", line)]
        if bouldering and len(fields) >= 2 and fields[1] in TOP:
            fields.insert(1, "боулдеринг")
        try:
            if not 3 <= len(fields) <= 6:
                raise ValueError
            grade, belay, top, style, falls, hangs = fields + ["-"] * (6 - len(fields))
            rows.append(GymRow(grade=grade, belay=BELAYS[belay], reached_top=TOP[top],
                               style=STYLES[style or "-"], falls=None if falls in ("", "-") else int(falls),
                               hangs=None if hangs in ("", "-") else int(hangs)))
        except (KeyError, ValueError, ValidationError):
            raise ValueError(f"Строка {number}. Проверьте порядок полей и значения.") from None
    return GymBatch(rows=rows)


async def handle(session, user, job, reply):
    command = job.payload["command"]
    if command not in ("gym:batch", "gym:batch:submit", "/cancel", "journal", "/journal", "/start"):
        return False
    dialog = await session.get(DialogState, user.id)
    draft = dialog if dialog and dialog.state == "gym_batch" else None
    back = [[button("← Текущая тренировка", "training:details:current")]]
    if command in ("/cancel", "journal", "/journal", "/start"):
        if draft:
            await session.delete(draft)
            if command == "/cancel":
                await reply(session, job, "Групповой ввод отменён.", back)
                return True
        return False
    training = await _active(session, user.id)
    if not training or training.environment != "indoor" or training.id != job.training_id:
        await reply(session, job, "Откройте текущую тренировку на скалодроме.")
        return True
    boulder = training.discipline == "bouldering"
    if command == "gym:batch":
        await dialog_set(session, user.id, "gym_batch", {"training_id": training.id})
        example = ("6A, да, флэш, 0, 0\n6B, нет, -, 1, 0" if boulder else
                   "6A, верхняя, да, флэш, 0, 0\n6B, нижняя, нет, -, 1, 0")
        await reply(session, job, "Отправьте до 30 пролазов одним сообщением. Каждая строка — новая трасса.\n"
            + ("Категория, " if boulder else "Категория, страховка, ") + "долез (да/нет), стиль, срывы, зависания.\n\n"
            + example + "\n\nПоследние три поля можно пропустить или поставить «-». "
            + ("Страховка — нижняя, верхняя, авто или боулдеринг. " if not boulder else "")
            + "Стили — онсайт, флэш, редпоинт, со срывом, с зависанием. /cancel — отмена.")
        return True
    if not draft or draft.data["training_id"] != training.id or draft.created_at < now() - timedelta(minutes=30):
        if draft:
            await session.delete(draft)
        await reply(session, job, "Групповой ввод устарел. Откройте его заново.", back)
        return True
    try:
        batch = parse(job.payload.get("gym_batch_text", ""), boulder)
        async with session.begin_nested():
            result = await save_batch(session, user.id, training.id, batch)
    except (ValueError, HTTPException) as exc:
        message = exc.detail if isinstance(exc, HTTPException) else str(exc)
        await reply(session, job, f"{message} Ничего не сохранено. Пришлите весь список заново или /cancel.")
        return True
    await session.delete(draft)
    await reply(session, job, f"Сохранено пролазов — {len(result['attemptIds'])}. До конца — {sum(r.reached_top for r in batch.rows)}.", back)
    return True
