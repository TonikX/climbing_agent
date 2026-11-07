"""Deterministic Telegram selection of a gym for a new or active training."""
from datetime import timedelta
from secrets import token_hex

from fastapi import HTTPException

from app.attempt_management import dialog_set
from app.catalog_search import search
from app.jobs import now
from app.public_models import DialogState
from app.telegram_format import button, menu, reply_menu
from app.tool_service import _active, execute_tool

DISCIPLINES = {"rope", "bouldering", "mixed"}


async def handle(session, user, job, reply):
    command = job.payload["command"]
    start = command.startswith("training:start:") and command.rsplit(":", 1)[1] in DISCIPLINES
    change = command == "training:location:change"
    callback = command.startswith("gym-place:")
    query = job.payload.get("gym_place_query")
    switching = command in ("/training", "training:start", "training:start:outdoor", "training:start:indoor", "/cancel")
    if not (start or change or callback or query or switching):
        return False
    dialog = await session.get(DialogState, user.id)
    draft = dialog.data if dialog and dialog.state == "gym_place" else None
    if switching:
        if draft:
            await session.delete(dialog)
            if command == "/cancel":
                await reply(session, job, "Выбор скалодрома отменён.", menu(bool(await _active(session, user.id))))
                return True
        return False

    training = await _active(session, user.id)
    if change and (not training or training.environment != "indoor"):
        return False
    if start or change:
        if start and training:
            await reply(session, job, "Тренировка уже начата.", menu(True))
            return True
        data = {"training_id": training.id} if change else {"discipline": command.rsplit(":", 1)[1]}
        await dialog_set(session, user.id, "gym_place", data)
        await reply(session, job, "Введите название скалодрома или город. Покажу совпадения из каталога. /cancel — отмена.")
        return True

    if not draft or dialog.created_at < now() - timedelta(minutes=30) or draft.get("training_id") != (training.id if training else None):
        if draft:
            await session.delete(dialog)
        await reply(session, job, "Выбор скалодрома устарел. Откройте его заново.", menu(bool(training)))
        return True
    if query:
        name = command.strip()
        if len(name) > 200 or not any(char.isalnum() for char in name):
            await reply(session, job, "Введите название или город до 200 символов.")
            return True
        items = (await search(session, user.id, "locations", name, location_type="gym"))["items"]
        token = token_hex(4)
        await dialog_set(session, user.id, "gym_place", {**draft, "token": token, "name": name,
                                                          "ids": [item["id"] for item in items]})
        rows = []
        for index, item in enumerate(items):
            name = item["name"] + (" (закрыт)" if item["closed"] else "")
            label = " · ".join(dict.fromkeys(x for x in (name, item["city"], item["address"] or item["region"],
                                                          None if item["city"] else item["country"]) if x))
            rows.append([button(label[:100], f"gym-place:{token}:{index}")])
        rows += [[button("➕ Использовать своё название", f"gym-place:{token}:own")], [button("Отмена", "/cancel")]]
        heading = "Выберите скалодром" if items else "В каталоге нет совпадений"
        await reply(session, job, heading + f" для «{name}». Можно уточнить название или сохранить своё."
                    "\nДанные каталога: © OpenStreetMap contributors · https://www.openstreetmap.org/copyright", rows)
        return True

    parts = command.split(":")
    if len(parts) != 3 or parts[1] != draft.get("token"):
        await reply(session, job, "Эта кнопка устарела. Используйте последний список.")
        return True
    choice = parts[2]
    if choice == "own":
        area = {"name": draft["name"], "type": "gym"}
    elif choice.isascii() and choice.isdecimal() and len(choice) <= 2 and int(choice) < len(draft["ids"]):
        area = {"id": draft["ids"][int(choice)]}
    else:
        return True
    payload = {"user": {"id": user.id}, "area": area}
    try:
        if training:
            await execute_tool(session, "update_climbing_training", {**payload, "trainingId": training.id}, job.id)
        else:
            await execute_tool(session, "start_climbing_training", {**payload, "startedAt": now().isoformat(),
                "environment": "indoor", "discipline": draft["discipline"]}, job.id)
    except HTTPException as exc:
        if exc.status_code not in (404, 409):
            raise
        await reply(session, job, "Не удалось выбрать скалодром. Уточните название и попробуйте ещё раз.")
        return True
    await session.delete(dialog)
    if training:
        await reply(session, job, "Скалодром сохранён.", menu(True))
    else:
        await reply(session, job, "🧗 Тренировка начата!", reply_menu(True, admin=user.role == "admin"))
        await reply(session, job, "Отправьте категорию и результат: «6b, флэш, верхняя». Название трассы, цвет и зона необязательны. "
                    "Для боулдеринга страховку указывать не нужно.", [[button("📖 Как записать пролаз", "attempt:help")]], suffix=":help")
    return True
