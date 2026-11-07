"""Atomic manual entry from the website, using the same journal domain rules."""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models import Location, Section, Route, TrainingSession
from app.schemas import TrainingCreate, AttemptResponse
from app.service import start_training
from app.tool_service import _user, _visible, _attempt
from app.catalog_capture import private_hierarchy


async def save(session, uid, command):
    user = await _user(session, {"id": uid})
    training = None
    if command.training_id:
        training = await session.scalar(select(TrainingSession).where(
            TrainingSession.id == command.training_id, TrainingSession.user_id == uid)
            .options(selectinload(TrainingSession.sections)).with_for_update())
        if not training:
            raise HTTPException(404, "Training not found")
        if training.status != "active":
            raise HTTPException(409, "Training is completed")
    indoor = (training.environment if training else command.environment) == "indoor"
    if not indoor and (not command.region or not command.sector or not command.name):
        raise HTTPException(422, "Specify region, sector and route name for outdoor climbing")
    area = await session.get(Location, command.location_id) if command.location_id else None
    section = await session.get(Section, command.section_id) if command.section_id else None
    route = await session.get(Route, command.route_id) if command.route_id else None
    if (command.location_id and not area) or (command.section_id and not section) or (command.route_id and not route):
        raise HTTPException(404, "Catalogue item not found")
    for item in (area, section, route):
        await _visible(session, item)
    if indoor and area and area.type != "gym":
        raise HTTPException(422, "Выберите скалодром")
    if route and (not section or route.section_id != section.id):
        raise HTTPException(422, "Route belongs to another sector")
    if section and (not area or section.location_id != area.id):
        raise HTTPException(422, "Sector belongs to another area")
    facts = {"region": area.name if area else command.region,
             "sector": section.name if section else command.sector,
             "location_type": "gym" if indoor else "outdoor",
             "create_region": area is None, "create_sector": section is None, "create_name": route is None}
    if area:
        facts["location_id"] = area.id
    if section:
        facts["section_id"] = section.id
    if not indoor and facts.get("region") and facts.get("sector"):
        await private_hierarchy(session, uid, facts, training)
        area = await session.get(Location, facts["location_id"])
        section = await session.get(Section, facts["section_id"])
    elif indoor and facts.get("region") and not area:
        from app.tool_service import _area
        area = await _area(session, {"name":facts["region"].strip(), "type":"gym"}) if facts["region"].strip() else None
    if not area and training and not command.region:
        area = await session.get(Location, training.primary_location_id) if training.primary_location_id else None
    if training is None:
        training = await start_training(session, uid, TrainingCreate(date=command.date,
            environment=command.environment, discipline=command.discipline, location_id=area.id if area else None, section_id=section.id if section else None))
    raw = command.model_dump(include={"name", "grade", "attempts", "falls", "hangs", "style", "belay", "notes", "color", "description"}, exclude_none=True)
    raw["isTest"] = command.is_test
    for key, value in (("reachedTop", command.reached_top), ("cleanAscent", command.clean_ascent)):
        if value is not None:
            raw[key] = value
    if route:
        raw.update(routeId=route.id, name=route.name)
    if command.continue_attempt_id:
        if route:
            raise HTTPException(422, "Choose a route or continue an attempt")
        raw.pop("name", None)
        raw["continueAttemptId"] = command.continue_attempt_id
    if indoor and command.sector:
        raw["zone"] = command.sector
    if area and not training.primary_location_id:
        training.primary_location_id = area.id
    attempt = await _attempt(session, training, area, section, raw, force_test=user.test_mode_enabled)
    return {"trainingId": training.id, "attempt": AttemptResponse.model_validate(attempt).model_dump(mode="json")}
