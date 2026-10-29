"""Incomplete AI entries stay in PostgreSQL until all required facts are known."""
from datetime import timedelta

from app.attempt_management import card, dialog_set
from app.jobs import now
from app.models import Location, RouteAttempt
from app.public_models import DialogState
from app.telegram_format import button, menu
from app.tool_service import _active, execute_tool

from app.attempt_fields import FIELDS, missing_fields


def clear_inferred(facts):
    # Recompute implications when a clarification contradicts an earlier draft.
    for key in facts.pop("_inferred_facts", []):
        if key in ("reached_top", "clean_ascent", "style", "falls", "hangs"):
            facts.pop(key, None)


async def place(session, training):
    area = await session.get(Location, training.primary_location_id) if training.primary_location_id else None
    sector = next((s for s in reversed(training.sections) if area and s.location_id == area.id), None)
    return {"region": area.name if area else None, "sector": sector.name if sector else None}


async def save_or_ask(session, user, job, intent, reply):
    training = await _active(session, user.id)
    if not training or training.id != job.training_id:
        await reply(session, job, "Запись не сохранена: начните тренировку и повторите запись.", menu(bool(training)))
        return
    dialog = await session.get(DialogState, user.id)
    pending = job.payload.get("pending_attempt")
    if pending and (not valid_draft(dialog, training.id) or dialog.data.get("token") != pending.get("token") or
                    dialog.data.get("training_id") != training.id):
        await reply(session, job, "Черновик уже изменён или отменён. Повторите запись через «Записать пролаз».")
        return
    facts = dict(pending.get("facts", {})) if pending else {}
    clear_inferred(facts)
    if intent.continue_current_route and not pending:
        previous = job.payload.get("last_route") or {}
        facts.update({k: previous[k] for k in ("name", "grade", "region", "sector", "belay", "color", "description") if previous.get(k)})
    # Defaults from Pydantic are not evidence supplied by the user/model.
    supplied = intent.model_dump(exclude_none=True, exclude_unset=True)
    # A correction replaces dependent draft facts, while contradictory facts in
    # the same message are still rejected by the shared outcome validator.
    if supplied.get("style") == "not_reached":
        for key in ("reached_top", "clean_ascent"):
            if key not in supplied:
                facts.pop(key, None)
    elif facts.get("style") == "not_reached" and (supplied.get("reached_top") is True or
            supplied.get("clean_ascent") is True or supplied.get("style") in ("onsight", "flash", "redpoint")):
        facts.pop("style", None)
        if "reached_top" not in supplied:
            facts.pop("reached_top", None)
        if "clean_ascent" not in supplied:
            facts.pop("clean_ascent", None)
    for key in (*FIELDS, "reached_top", "falls", "hangs", "attempts", "notes", "color", "description"):
        if key in supplied and supplied[key] not in ("", "unknown"):
            if key in ("region", "sector", "name") and supplied[key] != facts.get(key):
                from app.catalog_capture import reset_from
                reset_from(facts, key)
                if key == "region" and "sector" not in supplied:
                    facts.pop("sector", None)
            facts[key] = supplied[key]
    facts["is_test"] = bool(facts.get("is_test") or user.test_mode_enabled or intent.is_test or
                            job.payload["command"].casefold().startswith("тест"))
    defaults = await place(session, training)
    for key in ("region", "sector"):
        # A sector from another region cannot be inherited after a region change.
        if key == "sector" and facts.get("region", "").casefold() != (defaults.get("region") or "").casefold():
            continue
        if not facts.get(key) and defaults.get(key):
            facts[key] = defaults[key]
    if training.primary_location_id and not facts.get("create_region"):
        area = await session.get(Location, training.primary_location_id)
        if area and facts.get("region", "").casefold() == area.name.casefold():
            facts.setdefault("location_id", area.id)
            sector = next((s for s in reversed(training.sections) if s.location_id == area.id and
                           s.name.casefold() == facts.get("sector", "").casefold()), None)
            if sector:
                facts.setdefault("section_id", sector.id)
    if intent.continue_current_route and getattr(training,"environment","unknown") == "indoor" and not pending:
        previous = job.payload.get("last_route") or {}
        facts["continue_attempt_id"] = previous.get("id")
        if not facts["continue_attempt_id"]:
            await reply(session, job, "Нет предыдущей трассы в текущей тренировке.")
            return
    await complete_facts(session, user, job, training, facts, reply)


async def complete_facts(session, user, job, training, facts, reply, browse=False):
    from app.catalog_capture import resolve, private_hierarchy
    from app.grades import normalize_grade
    from app.route_input import route_name
    clear_inferred(facts)
    if facts.get("style") == "top_rope":
        facts.pop("style")  # Resume drafts created before top_rope was removed as a style.
        if facts.get("belay") in (None, "unknown", "top_rope"):
            facts["belay"] = "top_rope"
        else:
            facts.pop("belay")  # Conflicting old facts need clarification.
    if facts.get("grade"):
        facts["grade"] = normalize_grade(facts["grade"])
    if facts.get("name"):
        facts["name"] = route_name(facts["name"])
    indoor = getattr(training,"environment","unknown") == "indoor"
    if indoor:
        facts["indoor"] = True
        if getattr(training, "discipline", "mixed") == "bouldering" and facts.get("belay") in (None,"unknown"):
            facts["belay"] = "bouldering"
    if (not indoor or facts.get("place_only") or facts.get("route_id") or browse) and not await resolve(session, user, job, training, facts, reply, browse):
        return
    if facts.get("place_only"):
        await private_hierarchy(session, user.id, facts, training)
        await execute_tool(session, "update_climbing_training", {"user":{"id":user.id}, "trainingId":training.id,
            "area":{"id":facts["location_id"]}, "sector":{"id":facts["section_id"]}}, job.id)
        dialog = await session.get(DialogState, user.id)
        if dialog:
            await session.delete(dialog)
        await reply(session, job, "Место тренировки сохранено.\nРегион: "+facts["region"]+"\nСектор: "+facts["sector"], menu(True))
        return
    from app.attempt_outcome import infer_facts
    infer_facts(facts)
    missing = [FIELDS[key] for key in missing_fields(facts)]
    if missing:
        await dialog_set(session, user.id, "attempt_missing", {"form": "attempt_capture", "training_id": training.id,
                         "token": job.id, "facts": facts})
        await reply(session, job, "Пролаз пока не сохранён. Уточните:\n" + "\n".join("• " + x for x in missing) +
                    "\nОтветьте текстом или голосом. /cancel — отмена.",
                    ([[button("✍️ Уточнить вручную", "catalog:manual")]] if facts.get("name") or indoor else [])+
                    [[button("📚 Выбрать из каталога", "catalog:choose")]])
        return
    raw = {camel: facts[key] for key, camel in {"name": "name", "grade": "grade", "attempts": "attempts",
        "reached_top": "reachedTop", "clean_ascent": "cleanAscent", "falls": "falls", "hangs": "hangs",
        "style": "style", "belay": "belay", "notes": "notes", "is_test": "isTest", "color":"color", "description":"description"}.items() if key in facts}
    if facts.get("region") and facts.get("sector"):
        await private_hierarchy(session, user.id, facts, training)
    if indoor and facts.get("region") and not facts.get("location_id"):
        from app.tool_service import _area
        area = await _area(session, {"name":facts["region"], "type":"gym"})
        facts["location_id"] = area.id
    area_raw = {"id": facts["location_id"]} if facts.get("location_id") else None
    if facts.get("route_id"):
        raw["routeId"] = facts["route_id"]
    if indoor and facts.get("sector"):
        raw["zone"] = facts["sector"]
    if indoor and facts.get("continue_attempt_id"):
        for key in ("name", "routeId"):
            raw.pop(key, None)
        raw["continueAttemptId"] = facts["continue_attempt_id"]
    dto = await execute_tool(session, "append_climbing_attempt", {"user": {"id": user.id},
        "date": training.local_date.isoformat(), "area": area_raw, "sector": {"id": facts["section_id"]} if facts.get("section_id") else None, "attempt": raw}, job.id)
    dialog = await session.get(DialogState, user.id)
    if dialog and dialog.data.get("training_id") == training.id:
        await session.delete(dialog)
    saved = await session.get(RouteAttempt, dto["attemptId"])
    await reply(session, job, "Сохранено.\n" + await card(session, saved) +
                "\n\nХотите подробнее описать пролаз? Нажмите «✏️ Изменить», чтобы дополнить запись.",
                ([[button("🔁 Ещё попытка", "gym:repeat:"+saved.id)], [button("🆕 Другая трасса", "gym:new")]] if indoor else []) +
                [[button("✏️ Изменить", "am:pick:" + saved.id)],
                 [button("🧗 Текущая тренировка", "training:details:current")], [button("← Главное меню", "journal")]])


def valid_draft(dialog, training_id):
    return bool(dialog and dialog.data.get("form") == "attempt_capture" and
                dialog.data.get("training_id") == training_id and dialog.created_at >= now() - timedelta(minutes=30))
