"""Replace a selected ascent's route, including in completed trainings."""
import secrets
from app.telegram_format import button
from app.public_schemas import AttemptChanges

async def handle(session, user, job, dialog, reply):
    from app.attempt_management import locked_training, patch_rows, dialog_set, card
    from app.catalog_search import search
    command, data = job.payload["command"], dict(dialog.data)
    opening = command.startswith("am:route:")
    own = command.startswith("am:rn:")
    pick = command.startswith("am:rp:")
    paging = command.startswith("am:rg:")
    text = dialog.state in ("attempt_route", "attempt_route_own") and not command.startswith(("am:", "/"))
    if not (opening or own or pick or paging or text):
        return False
    if len(data.get("ids", [])) != 1:
        await reply(session, job, "Выберите один пролаз заново.")
        return True
    if (opening or own) and command.split(":")[-1] != data.get("editor_token"):
        await reply(session, job, "Карточка устарела. Выберите пролаз заново.")
        return True
    await locked_training(session, user.id, data["training_id"], data["version"])
    keyboard = [[button("✍️ Вписать свою трассу", "am:rn:"+data["editor_token"])],
                [button("← К пролазу", "am:pick:"+data["ids"][0])]]
    if opening or own:
        dialog.state = "attempt_route_own" if own else "attempt_route"
        dialog.data = {k:v for k,v in data.items() if k not in ("route_token", "route_ids", "route_query")}
        await reply(session, job, "Введите название своей трассы. Район, сектор и категория пока останутся прежними; их можно изменить в карточке." if own else
                    "Введите название трассы для поиска по всей БД. Бот предложит похожие варианты, либо можно вписать свою трассу.", keyboard)
        return True
    if pick or paging:
        parts = command.split(":")
        if len(parts) != 4 or parts[2] != data.get("route_token") or not parts[3].isdigit():
            await reply(session, job, "Список устарел. Повторите поиск.")
            return True
    changes = None
    if pick:
        index = int(parts[3])
        if index >= len(data.get("route_ids", [])):
            return True
        changes = AttemptChanges(route_id=data["route_ids"][index])
    elif text and dialog.state == "attempt_route_own":
        if not command.strip() or len(command.strip()) > 200:
            await reply(session, job, "Введите название длиной от 1 до 200 символов.")
            return True
        changes = AttemptChanges(route_id=None, name=command.strip())
    if changes:
        changed, version = await patch_rows(session, user.id, data["training_id"], data["version"], data["ids"], changes)
        await dialog_set(session, user.id, "training_selected", {"form":"attempt_manage", "training_id":data["training_id"],
            "version":version, "ids":data["ids"]})
        await reply(session, job, "Трасса изменена.\n"+await card(session, changed[0]),
                    [[button("✏️ Ещё изменить", "am:pick:"+changed[0].id)],
                     [button("← К тренировке", "tr:"+data["training_id"])]])
        return True
    query = data.get("route_query", "") if paging else command.strip()
    if not query or len(query) > 200:
        await reply(session, job, "Введите название длиной от 1 до 200 символов.")
        return True
    offset = int(parts[3]) if paging else 0
    result = await search(session, user.id, "routes", query, offset=offset)
    token = secrets.token_hex(4)
    dialog.state, dialog.data = "attempt_route", {**data, "route_query":query,
        "route_ids":[x["id"] for x in result["items"]], "route_token":token}
    options = [[button(" · ".join(str(v) for v in (x["name"], x.get("grade"), x.get("section"), x.get("location")) if v)[:120],
                       f"am:rp:{token}:{i}")] for i,x in enumerate(result["items"])]
    if result["next_offset"] is not None:
        options.append([button("Ещё варианты", f"am:rg:{token}:{result['next_offset']}")])
    await reply(session, job, "Выберите трассу. Район, сектор и категория обновятся по данным БД." if options else
                "Совпадений нет. Попробуйте другое название или впишите свою трассу.", options+keyboard)
    return True
