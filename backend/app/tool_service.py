from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.attempt_outcome import normalized_style, outcome, validated_belay, with_clean_counters
from app.idempotency import run_mutation
from app.models import ExternalRef, Gear, Location, Route, RouteAttempt, Section, TrainingSession, User


def _bad(message: str, code: int = 400) -> HTTPException:
    return HTTPException(status_code=code, detail=message)


def _norm(value: Any) -> str:
    return str(value or "").strip().casefold()


def _dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise _bad(f"Invalid datetime: {value}") from exc


def _date(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise _bad(f"Invalid date: {value}") from exc


def _today(user: User) -> date:
    try:
        return datetime.now(ZoneInfo(user.timezone)).date()
    except Exception:
        return datetime.now(UTC).date()


async def _add_refs(session: AsyncSession, entity_type: str, owner: Any, refs: Any) -> None:
    if entity_type != "user" and refs and not session.info.get("catalog_import"):
        raise _bad("Source references may only be assigned by a trusted importer", 403)
    owner_field = {"user": "user_id", "location": "location_id", "section": "section_id", "route": "route_id"}[entity_type]
    for raw in refs or []:
        if not isinstance(raw, dict) or not raw.get("system") or not raw.get("id"):
            continue
        existing = await session.scalar(select(ExternalRef).where(
            ExternalRef.system == str(raw["system"]),
            ExternalRef.entity_type == entity_type,
            ExternalRef.external_id == str(raw["id"]),
        ))
        if existing and getattr(existing, owner_field) != owner.id:
            raise _bad(f"External reference already belongs to another {entity_type}", 409)
        if not existing:
            existing = ExternalRef(system=str(raw["system"]), entity_type=entity_type,
                                   external_id=str(raw["id"]), url=raw.get("url"))
            setattr(existing, owner_field, owner.id)
            session.add(existing)
        elif raw.get("url"):
            existing.url = str(raw["url"])


async def _by_ref(session: AsyncSession, entity_type: str, refs: Any) -> Any | None:
    owner_field = {"user": "user_id", "location": "location_id", "section": "section_id", "route": "route_id"}[entity_type]
    model = {"user": User, "location": Location, "section": Section, "route": Route}[entity_type]
    for raw in refs or []:
        if isinstance(raw, dict) and raw.get("system") and raw.get("id"):
            ref = await session.scalar(select(ExternalRef).where(
                ExternalRef.system == str(raw["system"]), ExternalRef.entity_type == entity_type,
                ExternalRef.external_id == str(raw["id"]),
            ))
            if ref:
                return await session.get(model, getattr(ref, owner_field))
    return None


async def _user(session: AsyncSession, raw: dict[str, Any]) -> User:
    item = await session.get(User, str(raw["id"])) if raw.get("id") else None
    item = item or await _by_ref(session, "user", raw.get("externalRefs"))
    if not item:
        raise _bad("Authenticated user not found", 404)
    if item.status != "active":
        raise _bad("Account is blocked", 403)
    from app.db import set_user_context
    await set_user_context(session, item.id)
    return item


async def _catalog_area(session: AsyncSession, item: Any) -> Location:
    if isinstance(item, Location):
        return item
    section = item if isinstance(item, Section) else await session.get(Section, item.section_id)
    return await session.get(Location, section.location_id) if section else None


async def _visible(session: AsyncSession, item: Any) -> None:
    if item:
        area = await _catalog_area(session, item)
        if not area or not (area.visibility == "public" or area.owner_id == session.info.get("user_id")):
            raise _bad("Catalogue item not found", 404)


async def _writable(session: AsyncSession, item: Any) -> None:
    await _visible(session, item)
    area = await _catalog_area(session, item)
    if area.visibility != "private" or area.owner_id != session.info.get("user_id"):
        raise _bad("The public catalogue is read-only", 403)


async def _area(session: AsyncSession, raw: dict[str, Any] | None) -> Location | None:
    if not raw:
        return None
    item = await session.get(Location, str(raw["id"])) if raw.get("id") else None
    item = item or await _by_ref(session, "location", raw.get("externalRefs"))
    if not item and raw.get("name"):
        from app.catalog_search import search
        matches = [x for x in (await search(session, session.info.get("user_id"), "locations", str(raw["name"]),
            location_type=raw.get("type")))['items'] if x['match']=='exact']
        if raw.get("country"):
            matches = [x for x in matches if _norm(x['country']) == _norm(raw['country'])]
        if len(matches) > 1:
            raise _bad("Several areas match; select an area ID", 409)
        item = await session.get(Location, matches[0]['id']) if matches else None
    if raw.get("id") and not item:
        raise _bad("Area not found", 404)
    await _visible(session, item)
    if not item:
        if not raw.get("name"):
            raise _bad("Cannot create an area without a name")
        if not session.info.get("user_id"):
            raise _bad("Owner context required", 403)
        item = Location(owner_id=session.info["user_id"], visibility="private", type=raw.get("type", "outdoor"), name=str(raw["name"]), country=raw.get("country"),
                        latitude=raw.get("latitude"), longitude=raw.get("longitude"))
        session.add(item)
        await session.flush()
    elif raw.get("country") and not item.country:
        await _writable(session, item)
        item.country = str(raw["country"])
    await _add_refs(session, "location", item, raw.get("externalRefs"))
    return item


async def _section(session: AsyncSession, area: Location | None, raw: dict[str, Any] | None) -> Section | None:
    if not raw:
        return None
    item = await session.get(Section, str(raw["id"])) if raw.get("id") else None
    item = item or await _by_ref(session, "section", raw.get("externalRefs"))
    if raw.get("id") and not item:
        raise _bad("Sector not found", 404)
    await _visible(session, item)
    if not item and raw.get("name") and area:
        from app.catalog_search import search
        matches = [x for x in (await search(session, session.info.get("user_id"), "sections", str(raw["name"]), area.id))['items'] if x['match']=='exact']
        if len(matches) > 1:
            raise _bad("Several sectors match; select a sector ID", 409)
        item = await session.get(Section, matches[0]['id']) if matches else None
    if item and area and item.location_id != area.id:
        raise _bad("Sector does not belong to the selected area")
    if not item:
        if not raw.get("name"):
            raise _bad("Cannot create a sector without a name")
        if not area:
            raise _bad("An area is required to create a sector")
        await _writable(session, area)
        item = Section(location_id=area.id, type="wall" if area.type == "gym" else "sector", name=str(raw["name"]),
                       name_en=raw.get("name_en"), name_native=raw.get("name_native"))
        session.add(item)
        await session.flush()
    await _add_refs(session, "section", item, raw.get("externalRefs"))
    return item


async def _route(session: AsyncSession, section: Section | None, raw: dict[str, Any]) -> Route | None:
    from app.route_input import route_name
    if raw.get("name"):
        raw = {**raw, "name": route_name(raw["name"])}
    if raw.get("grade") is not None:
        raw = {**raw, "grade": _grade_key(raw["grade"])}
    item = await session.get(Route, str(raw["routeId"])) if raw.get("routeId") else None
    item = item or await _by_ref(session, "route", raw.get("externalRefs"))
    await _visible(session, item)
    if not item and raw.get("name") and section:
        from app.catalog_search import search
        matches = [x for x in (await search(session, session.info.get("user_id"), "routes", str(raw["name"]), section.id))['items'] if x['match']=='exact']
        if len(matches) > 1:
            raise _bad("Several routes match; select a route ID", 409)
        item = await session.get(Route, matches[0]['id']) if matches else None
    if item and section and item.section_id != section.id:
        raise _bad("Route does not belong to the selected sector")
    if not item and raw.get("name") and section:
        await _writable(session, section)
        item = Route(section_id=section.id, name=str(raw["name"]), grade=raw.get("grade"),
                     name_en=raw.get("name_en"), name_native=raw.get("name_native"))
        session.add(item)
        await session.flush()
    if item:
        if raw.get("grade") and not item.grade and (await _catalog_area(session, item)).visibility == "private":
            await _writable(session, item)
            item.grade = str(raw["grade"])
        await _add_refs(session, "route", item, raw.get("externalRefs"))
    elif raw.get("routeId"):
        raise _bad("Route not found", 404)
    return item


async def _gear_ids(session: AsyncSession, user_id: str, ids: Any) -> list[Gear]:
    if ids is None:
        return []
    values = [str(value) for value in ids]
    items = list((await session.scalars(select(Gear).where(Gear.user_id == user_id, Gear.id.in_(values)))).all()) if values else []
    if len(items) != len(set(values)):
        raise _bad("Unknown gear ID for this user")
    return items


async def _active(session: AsyncSession, user_id: str) -> TrainingSession | None:
    return await session.scalar(select(TrainingSession).options(
        selectinload(TrainingSession.attempts).selectinload(RouteAttempt.route).selectinload(Route.section),
        selectinload(TrainingSession.sections),
        selectinload(TrainingSession.gear)).where(
        TrainingSession.user_id == user_id, TrainingSession.status == "active").with_for_update())


async def _last_attempt(session: AsyncSession, user_id: str, active_only: bool = False,
                        training_id: str | None = None) -> RouteAttempt | None:
    query = select(RouteAttempt).join(TrainingSession).options(
        selectinload(RouteAttempt.route).selectinload(Route.section)).where(
        TrainingSession.user_id == user_id)
    if active_only:
        query = query.where(TrainingSession.status == "active")
    if training_id:
        query = query.where(RouteAttempt.training_id == training_id)
    return await session.scalar(query.order_by(RouteAttempt.created_at.desc(), RouteAttempt.sequence.desc()).limit(1))


async def _attempt(session: AsyncSession, training: TrainingSession, area: Location | None,
                   default_section: Section | None, raw: dict[str, Any], *, force_test: bool = False) -> RouteAttempt:
    from app.route_input import route_name
    if raw.get("name"):
        raw = {**raw, "name": route_name(raw["name"])}
    if raw.get("grade") is not None:
        raw = {**raw, "grade": _grade_key(raw["grade"])}
    await _visible(session, area)
    await _visible(session, default_section)
    previous = await _last_attempt(session, training.user_id, training_id=training.id)
    is_test = bool(raw.get("isTest", False) or force_test)
    indoor = training.environment == "indoor"
    continuing = bool(raw.get("continueCurrentRoute") or raw.get("continueAttemptId"))
    if raw.get("continueAttemptId"):
        previous = await session.scalar(select(RouteAttempt).options(selectinload(RouteAttempt.route).selectinload(Route.section)).where(RouteAttempt.id == raw["continueAttemptId"], RouteAttempt.training_id == training.id))
        if not previous:
            raise _bad("Attempt does not belong to this training", 404)
    if indoor and getattr(training, "discipline", "mixed") == "bouldering":
        if raw.get("belay") not in (None, "unknown", "bouldering"):
            raise _bad("Bouldering training requires bouldering belay", 422)
        raw = {**raw, "belay":"bouldering"}
    if continuing and not previous:
        raise _bad("There is no current route to continue", 409)
    if continuing and previous:
        if raw.get("routeId") or raw.get("name") or raw.get("sector"):
            raise _bad("continueCurrentRoute cannot be combined with another route", 409)
        raw = {**raw, "routeId": previous.route_id,
               "name": (previous.route_snapshot or {}).get("name"),
               "grade": (previous.route_snapshot or {}).get("grade"),
               "color": (previous.route_snapshot or {}).get("color"),
               "description": (previous.route_snapshot or {}).get("description"),
               "zone": (previous.route_snapshot or {}).get("zone")}
        if "belay" not in raw or raw.get("belay") == "unknown":
            raw["belay"] = previous.belay
        default_section = None
        area = await session.get(Location, previous.route_snapshot["areaId"]) if previous.route_snapshot.get("areaId") else None
        if previous.route:
            default_section = previous.route.section
        elif (previous.route_snapshot or {}).get("sectorId"):
            default_section = await session.get(Section, previous.route_snapshot["sectorId"])
        if default_section:
            area = await session.get(Location, default_section.location_id)
    section = await _section(session, area, raw.get("sector")) if raw.get("sector") else default_section
    anonymous = indoor and not raw.get("routeId") and (not raw.get("name") or (continuing and (previous.route_snapshot or {}).get("anonymous")))
    route = None if anonymous else await _route(session, section, raw)
    if route and not section:
        section = await session.get(Section, route.section_id)
    if section and not area:
        area = await session.get(Location, section.location_id)
    if area and section and area.id != section.location_id:
        raise _bad("Route does not belong to the selected area")
    sequence = int(await session.scalar(select(func.coalesce(func.max(RouteAttempt.sequence), 0)).where(
        RouteAttempt.training_id == training.id))) + 1
    same_as_previous = bool(not indoor and previous and (
        (route and previous.route_id == route.id) or
        (not route and _norm((previous.route_snapshot or {}).get("name")) == _norm(raw.get("name")) and
         _norm((previous.route_snapshot or {}).get("grade")) == _norm(raw.get("grade")))))
    route_session_key = (previous.route_session_key if previous and previous.is_test == is_test
                         and (continuing or same_as_previous) else None) \
        or f"route_session_{uuid4()}"
    attempt_number = int(await session.scalar(select(func.coalesce(func.max(RouteAttempt.attempt_number), 0)).where(
        RouteAttempt.training_id == training.id,
        RouteAttempt.route_session_key == route_session_key))) + 1
    if indoor and not raw.get("grade") and not (route and route.grade):
        raise _bad("Specify grade for a gym route", 422)
    if anonymous and not continuing:
        number = int(await session.scalar(select(func.count(func.distinct(RouteAttempt.route_session_key))).where(
            RouteAttempt.training_id == training.id, RouteAttempt.route_snapshot["anonymous"].as_boolean().is_(True)))) + 1
        raw = {**raw, "name":f"Трасса {number}"}
    if not route and not raw.get("name"):
        raise _bad("Specify route name or routeId", 422)
    raw = with_clean_counters(raw)
    facts = outcome(raw)
    belay = validated_belay(raw)
    falls = raw.get("falls")
    style = normalized_style(raw)
    if facts["clean_ascent"] is True and attempt_number > 1 and style == "unknown":
        style = "redpoint"
    item = RouteAttempt(
        training_id=training.id, route_id=route.id if route else None, sequence=sequence,
        route_session_key=route_session_key, attempt_number=attempt_number,
        attempts=int(raw.get("attempts") or 1), **facts,
        style=style, belay=belay,
        feel=str(raw.get("feel") or "unknown"), notes=raw.get("notes"),
        high_point=raw.get("highPoint"), total_moves=raw.get("totalMoves"), falls=falls, hangs=raw.get("hangs"),
        is_test=is_test,
        route_snapshot={"name": raw.get("name") or (route.name if route else None),
                        "grade": raw.get("grade") or (route.grade if route else None),
                        "areaId": area.id if area else None, "sectorId": section.id if section else None,
                        **({"anonymous":anonymous, "color":raw.get("color"), "description":raw.get("description"), "zone":raw.get("zone") or (section.name if section else None)} if indoor else {})},
    )
    session.add(item)
    if section and section not in training.sections:
        training.sections.append(section)
    training.version += 1
    await session.flush()
    return item


def _attempt_dict(item: RouteAttempt, route: Route | None = None, section: Section | None = None) -> dict[str, Any]:
    return {"id": item.id, "number": item.attempt_number, "sequence": item.sequence, "routeId": item.route_id,
            "routeSessionKey": item.route_session_key, "routeSnapshot": item.route_snapshot, "belay": item.belay,
            "attempts": item.attempts, "reachedTop": item.reached_top, "cleanAscent": item.clean_ascent, "style": item.style, "feel": item.feel,
            "highPoint": item.high_point, "totalMoves": item.total_moves, "falls": item.falls, "hangs": item.hangs,
            "notes": item.notes, "isTest": item.is_test, "route": _route_dict(route) if route else None,
            "sector": _section_dict(section) if section else None}


def _area_dict(item: Location | None) -> dict[str, Any] | None:
    return None if not item else {"id": item.id, "name": item.name, "country": item.country,
                                  "region": item.region,
                                  "type": item.type, "visibility": item.visibility,
                                  "latitude": float(item.latitude) if item.latitude is not None else None,
                                  "longitude": float(item.longitude) if item.longitude is not None else None}


def _section_dict(item: Section | None) -> dict[str, Any] | None:
    return None if not item else {"id": item.id, "areaId": item.location_id, "name": item.name,
                                  "name_en": item.name_en, "name_native": item.name_native}


def _route_dict(item: Route | None) -> dict[str, Any] | None:
    return None if not item else {"id": item.id, "sectorId": item.section_id, "name": item.name,
                                  "grade": item.grade, "name_en": item.name_en, "name_native": item.name_native}


def _gear_dict(item: Gear) -> dict[str, Any]:
    return {"id": item.id, "userId": item.user_id, "type": item.type, "brand": item.brand,
            "model": item.model, "size": item.size, "nickname": (item.attributes or {}).get("nickname"),
            "active": item.active, "notes": item.notes}


async def _start(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    current = await _active(session, user.id)
    if current:
        raise _bad("Finish the current training before starting another", 409)
    area = await _area(session, p.get("area"))
    if p.get("environment") == "indoor" and (not area or area.type != "gym"):
        raise _bad("Выберите скалодром или введите его название")
    section = await _section(session, area, p.get("sector"))
    item = TrainingSession(user_id=user.id, status="active", local_date=_date(p["date"]) if p.get("date") else _today(user),
                           started_at=_dt(p.get("startedAt")), timezone=user.timezone,
                           environment=p.get("environment") or "unknown", discipline=p.get("discipline") or "mixed", primary_location_id=area.id if area else None,
                           weather=p.get("weather"), notes=p.get("notes"), attempts=[],
                           sections=[section] if section else [], gear=await _gear_ids(session, user.id, p.get("gearIds")))
    session.add(item)
    await session.flush()
    return {"success": True, "trainingId": item.id, "status": "active"}


async def _append(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    raw_attempt = p.get("attempt") or p
    training = await _active(session, user.id)
    local_date = _date(p["date"]) if p.get("date") else _today(user)
    if training and training.local_date != local_date:
        raise _bad("Active training has a different date; finish it or explicitly start a new training", 409)
    area = await _area(session, p.get("area"))
    if not area and training and training.primary_location_id:
        area = await session.get(Location, training.primary_location_id)
    section = await _section(session, area, p.get("sector"))
    if not section and training and training.sections:
        section = next((s for s in reversed(training.sections) if not area or s.location_id == area.id), None)
    if not training:
        training = TrainingSession(user_id=user.id, status="active", local_date=local_date,
                                   timezone=user.timezone, environment="unknown",
                                   primary_location_id=area.id if area else None, attempts=[], sections=[], gear=[])
        session.add(training)
        await session.flush()
    if area and not training.primary_location_id:
        training.primary_location_id = area.id
    item = await _attempt(session, training, area, section, raw_attempt, force_test=user.test_mode_enabled)
    previous_best = await session.scalar(select(func.max(RouteAttempt.high_point)).where(
        RouteAttempt.route_session_key == item.route_session_key, RouteAttempt.id != item.id))
    has_clean = bool(await session.scalar(select(func.count(RouteAttempt.id)).where(
        RouteAttempt.route_session_key == item.route_session_key,
        RouteAttempt.clean_ascent.is_(True), RouteAttempt.is_test.is_(False))))
    snapshot = item.route_snapshot or {}
    return {
        "attemptId": item.id,
        "number": item.attempt_number,
        "route": {"name": snapshot.get("name"), "grade": snapshot.get("grade")},
        "outcome": {"reachedTop": item.reached_top, "cleanAscent": item.clean_ascent, "highPoint": item.high_point,
                   "totalMoves": item.total_moves, "falls": item.falls},
        "derived": {"isNewBest": item.high_point is not None and
                    (previous_best is None or item.high_point > previous_best),
                    "isProject": not has_clean},
        "isTest": item.is_test,
    }


async def _save(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    training = await _active(session, user.id) if p.get("mergeIntoActive") else None
    if training and training.local_date != _date(p["date"]):
        raise _bad("Summary date differs from active training date", 409)
    area = await _area(session, p.get("area"))
    if not area and training and training.primary_location_id:
        area = await session.get(Location, training.primary_location_id)
    section = await _section(session, area, p.get("sector"))
    if not section and training and training.sections:
        section = next((s for s in reversed(training.sections) if not area or s.location_id == area.id), None)
    merged = training is not None
    if not training:
        training = TrainingSession(user_id=user.id, status="completed", local_date=_date(p["date"]),
                                   timezone=user.timezone, completed_at=datetime.now(UTC), attempts=[], sections=[], gear=[])
        session.add(training)
        await session.flush()
    training.started_at = _dt(p.get("startedAt")) or training.started_at
    if p.get("durationMinutes") is not None: training.duration_minutes = int(p["durationMinutes"])
    if p.get("environment") and (not merged or p["environment"] != "unknown"): training.environment = p["environment"]
    if area: training.primary_location_id = area.id
    if p.get("weather"): training.weather = {**(training.weather or {}), **p["weather"]}
    if p.get("gearIds") is not None:
        for gear in await _gear_ids(session, user.id, p["gearIds"]):
            if gear not in training.gear: training.gear.append(gear)
    if p.get("physicalState"): training.physical_state = p["physicalState"]
    if p.get("notes"): training.notes = p["notes"]
    # Summaries are authoritative per route when there is one unambiguous match.
    for raw in p.get("routes") or []:
        route = await _route(session, section, raw)
        is_test = bool(raw.get("isTest", False) or user.test_mode_enabled)
        candidates = [a for a in training.attempts if a.is_test == is_test and ((route and a.route_id == route.id) or (
            not route and _norm(a.route_snapshot.get("name")) == _norm(raw.get("name")) and
            _norm(a.route_snapshot.get("grade")) == _norm(raw.get("grade"))))]
        if merged and len(candidates) > 1:
            raise _bad("Summary matches multiple attempts; correct them by attemptId instead of adding a route summary", 409)
        if merged and len(candidates) == 1:
            item = candidates[0]
            raw = with_clean_counters(raw, item)
            facts = outcome(raw, item)
            belay = validated_belay(raw, item)
            style = normalized_style(raw, item)
            for key, value in facts.items(): setattr(item, key, value)
            for source, target in (("attempts", "attempts"), ("falls", "falls"), ("hangs", "hangs"),
                                   ("belay", "belay"), ("feel", "feel"), ("notes", "notes")):
                if source in raw and (raw[source] is not None or source == "falls"):
                    setattr(item, target, raw[source])
            item.style = style
            item.belay = belay
            if "isTest" in raw or user.test_mode_enabled:
                item.is_test = bool(raw.get("isTest", False) or user.test_mode_enabled)
        else:
            await _attempt(session, training, area, section, raw, force_test=user.test_mode_enabled)
    if merged:
        training.version += 1
    await session.flush()
    count = await session.scalar(select(func.count(RouteAttempt.id)).where(RouteAttempt.training_id == training.id))
    return {"success": True, "merged": merged, "trainingId": training.id, "routeCount": count}


async def _update(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    training = await session.scalar(select(TrainingSession).options(
        selectinload(TrainingSession.sections), selectinload(TrainingSession.gear)).where(
        TrainingSession.id == str(p["trainingId"]), TrainingSession.user_id == user.id).with_for_update()) if p.get("trainingId") else await _active(session, user.id)
    if not training: raise _bad("No matching climbing training found", 404)
    area = await _area(session, p.get("area"))
    if not area and training.primary_location_id: area = await session.get(Location, training.primary_location_id)
    section = await _section(session, area, p.get("sector"))
    if p.get("durationMinutes") is not None: training.duration_minutes = int(p["durationMinutes"])
    if p.get("environment"): training.environment = p["environment"]
    if area: training.primary_location_id = area.id
    if section and section not in training.sections: training.sections.append(section)
    if p.get("weather"): training.weather = {**(training.weather or {}), **p["weather"]}
    if p.get("gearIds") is not None:
        for gear in await _gear_ids(session, user.id, p["gearIds"]):
            if gear not in training.gear: training.gear.append(gear)
    if p.get("physicalState"): training.physical_state = p["physicalState"]
    if p.get("notes"): training.notes = p["notes"]
    training.version += 1
    return {"success": True, "trainingId": training.id}


async def _attempt_target(session: AsyncSession, user_id: str, p: dict[str, Any]) -> RouteAttempt:
    if p.get("attemptId"):
        item = await session.scalar(select(RouteAttempt).join(TrainingSession).where(
            RouteAttempt.id == str(p["attemptId"]), TrainingSession.user_id == user_id).with_for_update())
    elif p.get("useLastAttempt"):
        item = await _last_attempt(session, user_id)
    else:
        raise _bad("attemptId or useLastAttempt=true is required")
    if not item:
        raise _bad("Climbing attempt not found", 404)
    return item


async def _update_attempt(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    item = await _attempt_target(session, user.id, p)
    p = with_clean_counters(p, item)
    facts = outcome(p, item)
    belay = validated_belay(p, item)
    style = normalized_style(p, item)
    for key, value in facts.items(): setattr(item, key, value)
    item.belay = belay
    updated: dict[str, Any] = {"reachedTop": item.reached_top, "cleanAscent": item.clean_ascent}
    mapping = {
        "highPoint": "high_point", "totalMoves": "total_moves", "falls": "falls", "hangs": "hangs", "belay": "belay", "isTest": "is_test",
        "feel": "feel", "notes": "notes",
    }
    for source, target in mapping.items():
        if source in p:
            setattr(item, target, p[source])
            updated[source] = p[source]
    if item.style != style:
        item.style = style
        updated["style"] = style
    training = await session.get(TrainingSession, item.training_id)
    training.version += 1
    return {"success": True, "attemptId": item.id, "number": item.attempt_number, "updated": updated}


async def _delete_attempt(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    item = await _attempt_target(session, user.id, p)
    attempt_id, route_session_key = item.id, item.route_session_key
    training = await session.get(TrainingSession, item.training_id)
    training.version += 1
    await session.delete(item)
    await session.flush()
    remaining = await session.scalar(select(func.count(RouteAttempt.id)).where(
        RouteAttempt.route_session_key == route_session_key)) if route_session_key else 0
    return {"success": True, "deletedAttemptId": attempt_id, "currentRouteAttempts": remaining}


def _grade_key(value: str | None) -> str:
    from app.grades import normalize_grade
    return normalize_grade(value) or ""


def _grade_rank(value: str | None) -> tuple[int, int, int, int]:
    if not value:
        return (-1, -1, -1, 0)
    grades = re.findall(r"(\d+)([ABC]?)(\+?)", _grade_key(value))
    ranks = {(int(number), "ABC".find(letter) if letter else -1, int(bool(plus)))
             for number, letter, plus in grades}
    # A split grade lies below its upper boundary, above its lower boundary.
    return (*max(ranks, default=(-1, -1, -1)), -1 if len(ranks) > 1 else 0)


def _historical_grade(attempt: RouteAttempt) -> str | None:
    # An explicitly unknown historical grade must not change after catalogue edits.
    snapshot = attempt.route_snapshot or {}
    if "grade" in snapshot:
        return _grade_key(snapshot["grade"]) or None
    return (_grade_key(attempt.route.grade) or None) if attempt.route else None


def _summary(attempts: list[RouteAttempt]) -> dict[str, Any]:
    from app.statistics_belays import reached_by_belay, ascents_by_belay
    attempts = [a for a in attempts if not a.is_test]
    sessions = {a.route_session_key or a.id for a in attempts}
    completed = {a.route_session_key or a.id for a in attempts if a.clean_ascent is True}
    reached = {a.route_session_key or a.id for a in attempts if a.reached_top is True}
    projects = sessions - completed
    grades = [_historical_grade(a) for a in attempts]
    max_grade = max((grade for grade in grades if grade), key=_grade_rank, default=None)
    def outcome_max(field):
        return max((grade for a, grade in zip(attempts, grades)
                    if grade and getattr(a, field) is True), key=_grade_rank, default=None)
    attempts_count = sum(a.attempts for a in attempts)
    # Count each completed route once, using its first successful ascent.
    sends: dict[str, RouteAttempt] = {}
    for attempt in sorted(attempts, key=lambda a: a.sequence):
        if attempt.clean_ascent is True:
            sends.setdefault(attempt.route_session_key or attempt.id, attempt)
    styles = {style: sum(a.style == style for a in sends.values())
              for style in ("onsight", "flash", "redpoint", "unknown")}
    return {
        "reachedByBelay": reached_by_belay(attempts),
        "ascentsByBelay": ascents_by_belay(attempts),
        "ascentsCount": sum(a.reached_top is True for a in attempts),
        "routesCount": len(sessions),
        "attemptsCount": attempts_count,
        "completionRate": len(completed) / len(sessions) if sessions else 0,
        "attemptsPerRoute": attempts_count / len(sessions) if sessions else None,
        "attemptsPerCompletedRoute": attempts_count / len(completed) if completed else None,
        "completedRoutes": len(completed),
        "reachedTopRoutes": len(reached),
        "unknownCleanRoutes": len({a.route_session_key or a.id for a in attempts if a.clean_ascent is None} - completed),
        "activeProjects": len(projects),
        "onsightCount": styles["onsight"],
        "flashCount": styles["flash"],
        "redpointCount": styles["redpoint"],
        "topRopeStyleAttemptsCount": 0,  # Deprecated response field; upper rope is only belay.
        "unknownStyleCount": styles["unknown"],
        "withFallsAttemptsCount": sum(a.attempts for a in attempts if a.style == "with_falls"),
        "withHangsAttemptsCount": sum(a.attempts for a in attempts if a.style == "with_hangs"),
        "leadAttemptsCount": sum(a.attempts for a in attempts if a.belay == "lead"),
        "topRopeAttemptsCount": sum(a.attempts for a in attempts if a.belay == "top_rope"),
        "autoBelayAttemptsCount": sum(a.attempts for a in attempts if a.belay == "auto_belay"),
        "boulderingAttemptsCount": sum(a.attempts for a in attempts if a.belay == "bouldering"),
        "unknownBelayAttemptsCount": sum(a.attempts for a in attempts if a.belay == "unknown"),
        "maxGrade": max_grade,
        "maxAttemptedGrade": max_grade,
        "maxReachedTopGrade": outcome_max("reached_top"),
        "maxCompletedGrade": outcome_max("clean_ascent"),
    }


def _duration_minutes(training: TrainingSession) -> int | None:
    if training.duration_minutes is not None:
        return training.duration_minutes
    if not training.started_at:
        return None
    started = training.started_at
    if started.tzinfo is None:
        started = started.replace(tzinfo=UTC)
    end = training.completed_at or datetime.now(UTC)
    return max(0, int((end - started).total_seconds() // 60))


def _period_summary(rows: list[tuple[TrainingSession, RouteAttempt]]) -> dict[str, Any]:
    rows = [(t, a) for t, a in rows if not a.is_test]
    trainings = {t.id: t for t, _ in rows}
    durations = [value for t in trainings.values() if (value := _duration_minutes(t)) is not None]
    return {"trainingsCount": len(trainings), "durationMinutes": sum(durations),
            **_summary([a for _, a in rows])}


def _grade_breakdown(attempts: list[RouteAttempt]) -> list[dict[str, Any]]:
    from app.statistics_pyramid import counts, dimensions
    grouped: dict[str, list[RouteAttempt]] = {}
    for a in attempts:
        if a.is_test:
            continue
        grade = _historical_grade(a)
        grouped.setdefault(grade or "Без категории", []).append(a)
    return [{"grade": grade, **_summary(values), "pyramid": counts(values), **dimensions(values)} for grade, values in
            sorted(grouped.items(), key=lambda item: _grade_rank(item[0]), reverse=True)]


def _comparison(current: dict, previous: dict) -> dict[str, str | None]:
    changes = {}
    for key in ("trainingsCount", "completedRoutes", "completionRate",
                "attemptsPerCompletedRoute", "maxCompletedGrade"):
        before, after = previous.get(key), current.get(key)
        if before is None or after is None:
            changes[key] = None
            continue
        if key == "maxCompletedGrade":
            before, after = _grade_rank(before), _grade_rank(after)
        changes[key] = "up" if after > before else "down" if after < before else "equal"
    return changes


def _progress_periods(rows: list[tuple[TrainingSession, RouteAttempt]]) -> list[dict[str, Any]]:
    months: dict[str, list[tuple[TrainingSession, RouteAttempt]]] = {}
    for t, a in rows:
        if not a.is_test:
            months.setdefault(t.local_date.strftime("%Y-%m"), []).append((t, a))
    periods = [{"period": period, **_period_summary(values)}
               for period, values in sorted(months.items(), reverse=True)[:6]]
    for current, previous in zip(periods, periods[1:]):
        current["comparison"] = _comparison(current, previous)
    return periods


def _route_groups(training: TrainingSession, attempts: list[RouteAttempt]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for attempt in sorted(attempts, key=lambda value: value.sequence):
        key = attempt.route_session_key or attempt.id
        snapshot = attempt.route_snapshot or {}
        group = groups.setdefault(key, {
            "route": {"name": snapshot.get("name"), "grade": snapshot.get("grade")},
            "section": next(({"id": section.id, "name": section.name} for section in training.sections
                             if section.id == snapshot.get("sectorId")), None),
            "attempts": [],
        })
        group["attempts"].append(_attempt_dict(attempt, attempt.route))
    return list(groups.values())


async def _get_current(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    training = await _active(session, user.id)
    if not training:
        return {"active": False, "testMode": user.test_mode_enabled}
    if not p.get("includeTest") and not any(not a.is_test for a in training.attempts):
        return {"active": False, "testMode": user.test_mode_enabled}
    area = await session.get(Location, training.primary_location_id) if training.primary_location_id else None
    attempts = [a for a in training.attempts if p.get("includeTest") or not a.is_test]
    response: dict[str, Any] = {
        "active": True, "id": training.id, "status": training.status,
        "environment":training.environment, "discipline":training.discipline,
        "testMode": user.test_mode_enabled,
        "date": training.local_date.isoformat(), "durationMinutes": _duration_minutes(training),
        "location": {"name": area.name} if area else None,
        "summary": _summary(attempts),
    }
    if p.get("detail", "summary") == "full":
        response["routes"] = _route_groups(training, attempts)
    return response


async def _set_test_mode(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    if user.role != "admin":
        raise _bad("Test mode is available only to administrators", 403)
    user.test_mode_enabled = bool(p["enabled"])
    await session.flush()
    return {"success": True, "enabled": user.test_mode_enabled}


async def _statistics_rows(session: AsyncSession, user_id: str, start: date | None,
                           end: date | None, *, region=None, area_id=None, environment=None) -> list[tuple[TrainingSession, RouteAttempt]]:
    query = select(TrainingSession).options(
        selectinload(TrainingSession.attempts).selectinload(RouteAttempt.route)).where(
        TrainingSession.user_id == user_id)
    if start: query = query.where(TrainingSession.local_date >= start)
    if end: query = query.where(TrainingSession.local_date <= end)
    trainings = list((await session.scalars(query)).unique().all())
    matching = None
    if (region or area_id or environment) and trainings:
        from app.training_places import attempt_filters
        matching = set((await session.scalars(select(RouteAttempt.id).join(TrainingSession).where(
            TrainingSession.user_id == user_id,
            TrainingSession.id.in_([item.id for item in trainings]),
            attempt_filters(region=region, area_id=area_id, environment=environment)))).all())
    return [(training, attempt) for training in trainings for attempt in training.attempts
            if not attempt.is_test and (matching is None or attempt.id in matching)]


def _filter_statistics_rows(rows, p: dict[str, Any]):
    route_name, grade = _norm(p.get("route")), _grade_key(p.get("grade"))
    def matches(attempt):
        snapshot = attempt.route_snapshot or {}
        name = _norm(snapshot.get("name", attempt.route.name if attempt.route else None))
        category = _historical_grade(attempt)
        return (not p.get("routeId") or attempt.route_id == p["routeId"]) and \
               (not route_name or route_name in name) and (not grade or grade == category)
    return [(training, attempt) for training, attempt in rows if matches(attempt)
            and (not p.get("discipline") or (attempt.belay == "bouldering") == (p["discipline"] == "bouldering"))]


async def _statistics(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    today, scope = _today(user), p.get("scope", "week")
    start: date | None = _date(p["dateFrom"]) if p.get("dateFrom") else None
    end: date | None = _date(p["dateTo"]) if p.get("dateTo") else None
    previous_start = previous_end = None
    anchor = start or end or today
    if scope == "week":
        start = start or anchor - timedelta(days=anchor.weekday())
        end = end or (today if start <= today <= start + timedelta(days=6) else start + timedelta(days=6))
        previous_start, previous_end = start - timedelta(days=7), start - timedelta(days=1)
    elif scope == "month":
        start = start or anchor.replace(day=1)
        next_month = (anchor.replace(day=1) + timedelta(days=32)).replace(day=1)
        end = end or (today if start <= today < next_month else next_month - timedelta(days=1))
        previous_end = start.replace(day=1) - timedelta(days=1)
        previous_start = previous_end.replace(day=1)
    if start and end and start > end:
        raise _bad("dateFrom must not be after dateTo", 422)
    if scope == "last_training":
        training = await session.scalar(select(TrainingSession).options(
            selectinload(TrainingSession.attempts).selectinload(RouteAttempt.route),
            selectinload(TrainingSession.sections)).where(
            TrainingSession.user_id == user.id,
            TrainingSession.status == "completed",
            TrainingSession.attempts.any(RouteAttempt.is_test.is_(False)),
        ).order_by(TrainingSession.local_date.desc(), TrainingSession.started_at.desc().nullslast(),
                   TrainingSession.created_at.desc(), TrainingSession.id.desc()).limit(1))
        if not training:
            return {"scope": scope, "training": None}
        attempts = [attempt for attempt in training.attempts if not attempt.is_test]
        area = await session.get(Location, training.primary_location_id) if training.primary_location_id else None
        result = {"scope": scope, "training": {
            "trainingId": training.id, "date": training.local_date.isoformat(),
            "location": _area_dict(area), "durationMinutes": _duration_minutes(training),
            **_summary(attempts),
        }}
        if p.get("detail") == "full":
            result["training"]["routes"] = _route_groups(training, attempts)
        return result
    places = {"region": p.get("region"), "area_id": p.get("areaId"), "environment": p.get("environment")}
    rows = _filter_statistics_rows(await _statistics_rows(session, user.id, start, end, **places), p)
    attempts = [attempt for _, attempt in rows]
    result = {"scope": scope, "dateFrom": start.isoformat() if start else None,
              "dateTo": end.isoformat() if end else None,
              **_period_summary(rows)}
    if p.get("grade"):
        result["grade"] = p["grade"]
    if previous_start and previous_end:
        previous_rows = _filter_statistics_rows(
            await _statistics_rows(session, user.id, previous_start, previous_end, **places), p)
        result["previousPeriod"] = {
            "dateFrom": previous_start.isoformat(), "dateTo": previous_end.isoformat(),
            **_period_summary(previous_rows),
        }
        result["comparison"] = _comparison(result, result["previousPeriod"])
    if scope in ("month", "all"):
        result["grades"] = _grade_breakdown(attempts)
    if scope == "projects":
        latest: dict[str, RouteAttempt] = {}
        for attempt in attempts:
            key = attempt.route_session_key or attempt.id
            if key not in latest or attempt.sequence > latest[key].sequence:
                latest[key] = attempt
        limit = min(int(p.get("limit") or 10), 50)
        clean_keys = {a.route_session_key or a.id for a in attempts if a.clean_ascent is True}
        result["projects"] = [
            {"route": {"name": (a.route_snapshot or {}).get("name"),
                       "grade": (a.route_snapshot or {}).get("grade")},
             "highPoint": a.high_point, "totalMoves": a.total_moves, "falls": a.falls}
            for key, a in latest.items() if key not in clean_keys
        ][:limit]
    elif scope == "grades":
        result["grades"] = _grade_breakdown(attempts)
    elif scope == "locations":
        grouped_rows: dict[str | None, list[RouteAttempt]] = {}
        training_by_location: dict[str | None, set[str]] = {}
        for training, attempt in rows:
            location_id=(attempt.route_snapshot or {}).get("areaId",training.primary_location_id)
            grouped_rows.setdefault(location_id, []).append(attempt)
            training_by_location.setdefault(location_id, set()).add(training.id)
        locations = {location.id: location for location in (await session.scalars(
            select(Location).where(Location.id.in_([key for key in grouped_rows if key])))).all()}
        result["locations"] = [
            {"location": _area_dict(locations.get(location_id)),
             "trainingsCount": len(training_by_location[location_id]), **_summary(values)}
            for location_id, values in grouped_rows.items()
        ]
        result["locations"].sort(key=lambda value: value["attemptsCount"], reverse=True)
    elif scope == "progress":
        result["periods"] = _progress_periods(rows)
    elif scope == "records":
        completed = [attempt for attempt in attempts if attempt.clean_ascent is True]
        completed_grades = [_historical_grade(attempt) for attempt in completed]
        result["records"] = {
            "highestCompletedGrade": max((grade for grade in completed_grades if grade), key=_grade_rank, default=None),
            "highestFlashGrade": max((_historical_grade(attempt)
                                      for attempt in completed if attempt.style == "flash"),
                                     key=_grade_rank, default=None),
            "highestRedpointGrade": max((_historical_grade(attempt)
                                         for attempt in completed if attempt.style == "redpoint"),
                                        key=_grade_rank, default=None),
            "totalTrainings": result["trainingsCount"],
            "totalAttempts": result["attemptsCount"],
            "totalCompletedRoutes": result["completedRoutes"],
        }
    return result


async def _finish(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    training = await _active(session, user.id)
    if not training: raise _bad("No active climbing training found", 404)
    training.status, training.completed_at = "completed", datetime.now(UTC)
    if p.get("durationMinutes") is not None: training.duration_minutes = int(p["durationMinutes"])
    if p.get("physicalState"): training.physical_state = p["physicalState"]
    if p.get("notes"): training.notes = p["notes"]
    training.version += 1
    return {"success": True, "trainingId": training.id, "status": "completed", "routeCount": len(training.attempts)}


async def _upsert_gear(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user, raw = await _user(session, p["user"]), p["gear"]
    item = await session.get(Gear, str(raw["id"])) if raw.get("id") else None
    if raw.get("id") and (not item or item.user_id != user.id): raise _bad("Gear not found", 404)
    if not item:
        item = await session.scalar(select(Gear).where(
            Gear.user_id == user.id, Gear.type == raw["type"],
            func.lower(func.coalesce(Gear.brand, "")) == _norm(raw.get("brand")),
            func.lower(func.coalesce(Gear.model, "")) == _norm(raw.get("model")),
            func.lower(func.coalesce(Gear.size, "")) == _norm(raw.get("size"))))
    if not item:
        item = Gear(user_id=user.id, type=raw["type"]); session.add(item)
    for key in ("brand", "model", "size", "active", "notes"):
        if key in raw: setattr(item, key, raw[key])
    if "nickname" in raw: item.attributes = {**(item.attributes or {}), "nickname": raw["nickname"]}
    await session.flush()
    return {"success": True, "gear": _gear_dict(item)}


async def _find_routes(session: AsyncSession, p: dict[str, Any]) -> dict[str, Any]:
    user = await _user(session, p["user"])
    query = select(Route).join(Section).join(Location).where(
        or_(Location.visibility == "public", Location.owner_id == user.id))
    for key, column in (("name", Route.name), ("sector", Section.name), ("area", Location.name)):
        if p.get(key):
            query = query.where(column.ilike("%" + str(p[key]).replace("%", "\\%").replace("_", "\\_") + "%"))
    if p.get("grade"):
        query = query.where(func.lower(Route.grade) == _norm(p["grade"]))
    items = list((await session.scalars(query.options(
        selectinload(Route.section).selectinload(Section.location)).order_by(Route.id).limit(100))).all())
    result = []
    for item in items:
        section, area = item.section, item.section.location
        if p.get("name") and _norm(p["name"]) not in _norm(item.name): continue
        if p.get("grade") and _norm(p["grade"]) != _norm(item.grade): continue
        if p.get("sector") and _norm(p["sector"]) not in _norm(section.name): continue
        if p.get("area") and _norm(p["area"]) not in _norm(area.name): continue
        result.append({**_route_dict(item), "sector": _section_dict(section), "area": _area_dict(area)})
    return {"count": len(result), "routes": result}


async def _get_trainings(session: AsyncSession, p: dict[str, Any], *, export_all: bool = False) -> dict[str, Any]:
    query = select(TrainingSession).options(
        selectinload(TrainingSession.attempts).selectinload(RouteAttempt.route).selectinload(Route.section),
        selectinload(TrainingSession.sections), selectinload(TrainingSession.gear))
    user = await _user(session, p.get("user") or {})
    query = query.where(TrainingSession.user_id == user.id)
    if not p.get("includeTest"):
        from app.training_visibility import not_test_only
        query = query.where(not_test_only())
    if p.get("status"): query = query.where(TrainingSession.status == p["status"])
    if p.get("dateFrom"): query = query.where(TrainingSession.local_date >= _date(p["dateFrom"]))
    if p.get("dateTo"): query = query.where(TrainingSession.local_date <= _date(p["dateTo"]))
    items = list((await session.scalars(query.order_by(TrainingSession.local_date.desc(), TrainingSession.created_at.desc()))).unique().all())
    result = []
    for item in items:
        area = await session.get(Location, item.primary_location_id) if item.primary_location_id else None
        attempts = [a for a in item.attempts if p.get("includeTest") or not a.is_test]
        if p.get("area") and _norm(p["area"]) not in _norm(area.name if area else None): continue
        def attempt_matches(a: RouteAttempt) -> bool:
            route, snapshot = a.route, a.route_snapshot or {}
            section = route.section if route else next((s for s in item.sections if s.id == snapshot.get("sectorId")), None)
            return (not p.get("sector") or _norm(p["sector"]) in _norm(section.name if section else None)) and \
                   (not p.get("route") or _norm(p["route"]) in _norm(snapshot.get("name", route.name if route else None))) and \
                   (not p.get("grade") or _norm(p["grade"]) == _norm(snapshot.get("grade", route.grade if route else None)))
        if (p.get("sector") or p.get("route") or p.get("grade")) and not any(attempt_matches(a) for a in attempts): continue
        result.append({"id": item.id, "userId": item.user_id, "status": item.status,
                       "createdAt": item.created_at.isoformat(), "completedAt": item.completed_at.isoformat() if item.completed_at else None,
                       "date": item.local_date.isoformat(), "startedAt": item.started_at.isoformat() if item.started_at else None,
                       "durationMinutes": item.duration_minutes, "environment": item.environment,
                       "areaId": item.primary_location_id, "sectorIds": [s.id for s in item.sections],
                       "weather": item.weather, "gearIds": [g.id for g in item.gear],
                       "physicalState": item.physical_state, "notes": item.notes,
                       "user": {"id": user.id, "name": user.name, "timezone": user.timezone},
                       "area": _area_dict(area), "sectors": [_section_dict(s) for s in item.sections],
                       "gear": [_gear_dict(g) for g in item.gear],
                       "routes": [_attempt_dict(a, a.route, a.route.section if a.route else next((s for s in item.sections if s.id == (a.route_snapshot or {}).get("sectorId")), None)) for a in attempts]})
        if not export_all and len(result) >= min(max(int(p.get("limit") or 100), 1), 100): break
    return {"count": len(result), "trainings": result}


HANDLERS = {
    "start_climbing_training": _start, "append_climbing_attempt": _append,
    "save_climbing_training": _save, "update_climbing_training": _update,
    "update_climbing_attempt": _update_attempt, "delete_climbing_attempt": _delete_attempt,
    "finish_climbing_training": _finish, "upsert_climbing_gear": _upsert_gear,
    "find_climbing_routes": _find_routes, "get_current_climbing_training": _get_current,
    "get_climbing_trainings": _get_trainings, "get_climbing_statistics": _statistics,
    "set_climbing_test_mode": _set_test_mode,
}


READ_OPERATIONS = {"find_climbing_routes", "get_current_climbing_training",
                   "get_climbing_trainings", "get_climbing_statistics"}


async def execute_tool(session: AsyncSession, operation: str, payload: dict[str, Any],
                       idempotency_key: str | None = None) -> dict[str, Any]:
    handler = HANDLERS.get(operation)
    if not handler: raise _bad("Unknown climbing operation", 404)
    await _user(session, payload.get("user") or {})
    if operation not in READ_OPERATIONS:
        user = await _user(session, payload["user"])
        return await run_mutation(session, user.id, operation, idempotency_key, payload,
                                  lambda: handler(session, payload))
    return await handler(session, payload)
