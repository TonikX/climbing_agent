"""Administrator-only user directory, aggregate stats and feedback inbox."""
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.db import get_control_session
from app.models import (
    ExternalRef, Location, Route, RouteAttempt, Section, TrainingPhoto,
    TrainingSession, User,
)
from app.public_models import AuditEvent, Feedback
from app.security import current_user_id

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
Session = Annotated[AsyncSession, Depends(get_control_session, scope="function")]
UserId = Annotated[str, Depends(current_user_id)]

Role = Literal["user", "support", "admin"]
UserStatus = Literal["pending_approval", "active", "blocked"]
FeedbackStatus = Literal["new", "read", "resolved"]


async def require_admin(session: AsyncSession, uid: str) -> User:
    actor = await session.get(User, uid)
    if not actor or actor.status != "active" or actor.role != "admin":
        raise HTTPException(403, "Administrator access required")
    return actor


class AdminUserOut(BaseModel):
    id: str
    name: str
    status: str
    role: str
    timezone: str
    created_at: datetime
    telegram_id: str | None = None
    vk_id: str | None = None
    trainings_count: int = 0
    ascents_count: int = 0
    last_activity_at: datetime | None = None


class AdminUserPage(BaseModel):
    items: list[AdminUserOut]
    total: int
    offset: int
    limit: int


class AdminUserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    timezone: str = Field(default="Europe/Moscow", min_length=1, max_length=100)
    role: Role = "user"
    status: UserStatus = "active"
    telegram_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,19}$")
    vk_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,19}$")

    @field_validator("timezone")
    @classmethod
    def valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Unknown IANA timezone")
        return value


class AdminFeedbackOut(BaseModel):
    id: str
    user_id: str | None = None
    user_name: str | None = None
    kind: str
    message: str
    contact: str | None = None
    page: str | None = None
    status: str
    created_at: datetime


class AdminFeedbackPage(BaseModel):
    items: list[AdminFeedbackOut]
    total: int
    offset: int
    limit: int


class FeedbackPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: FeedbackStatus


class AdminStats(BaseModel):
    users: dict[str, int]
    trainings: dict[str, int]
    ascents: dict[str, int]
    photos: dict[str, int]
    feedback: dict[str, int]
    catalog: dict[str, int]


def _identities(user: User) -> tuple[str | None, str | None]:
    refs = [ref for ref in user.external_refs if ref.entity_type == "user"]
    telegram = next((ref.external_id for ref in refs if ref.system == "telegram"), None)
    vk = next((ref.external_id for ref in refs if ref.system == "vk"), None)
    return telegram, vk


def _user_out(user: User, trainings: int = 0, ascents: int = 0) -> AdminUserOut:
    telegram, vk = _identities(user)
    moments = [value for value in (user.last_fast_job_at, user.last_ai_job_at) if value]
    return AdminUserOut(
        id=user.id, name=user.name, status=user.status, role=user.role,
        timezone=user.timezone, created_at=user.created_at,
        telegram_id=telegram, vk_id=vk,
        trainings_count=int(trainings or 0), ascents_count=int(ascents or 0),
        last_activity_at=max(moments) if moments else None)


def _user_filters(q: str | None, status: str | None):
    conditions = []
    if q:
        term = q.strip()
        like = f"%{term}%"
        ref_match = select(ExternalRef.id).where(
            ExternalRef.user_id == User.id, ExternalRef.entity_type == "user",
            ExternalRef.external_id.ilike(like)).exists()
        conditions.append(or_(User.name.ilike(like), User.id == term, ref_match))
    if status:
        conditions.append(User.status == status)
    return conditions


@router.get("/users", response_model=AdminUserPage)
async def list_users(
    session: Session, uid: UserId,
    q: str | None = Query(default=None, max_length=200),
    status: UserStatus | None = None,
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=25, ge=1, le=100),
):
    await require_admin(session, uid)
    conditions = _user_filters(q, status)
    total = await session.scalar(select(func.count(User.id)).where(*conditions)) or 0
    users = (await session.scalars(
        select(User)
        .options(selectinload(User.external_refs))
        .where(*conditions)
        .order_by(User.created_at.desc(), User.id.desc())
        .offset(offset).limit(limit)
    )).all()
    totals = {}
    if users:
        has_totals = await session.scalar(text(
            "SELECT to_regprocedure('admin_user_journal_totals(varchar[])') IS NOT NULL"))
        if has_totals:
            rows = await session.execute(text(
                "SELECT * FROM admin_user_journal_totals(CAST(:ids AS varchar[]))"
            ), {"ids": [user.id for user in users]})
            totals = {uid: (trainings, ascents) for uid, trainings, ascents in rows}
        else:
            for user in users:
                trainings = await session.scalar(select(func.count(TrainingSession.id)).where(
                    TrainingSession.user_id == user.id)) or 0
                ascents = await session.scalar(select(func.count(RouteAttempt.id)).join(
                    TrainingSession, TrainingSession.id == RouteAttempt.training_id).where(
                    TrainingSession.user_id == user.id, RouteAttempt.reached_top.is_(True),
                    RouteAttempt.is_test.is_(False))) or 0
                totals[user.id] = (trainings, ascents)
    return AdminUserPage(
        items=[_user_out(user, *totals.get(user.id, (0, 0))) for user in users],
        total=int(total), offset=offset, limit=limit)


@router.post("/users", response_model=AdminUserOut, status_code=201)
async def create_user(command: AdminUserCreate, session: Session, uid: UserId):
    actor = await require_admin(session, uid)
    identities = [(system, value) for system, value in
                  (("telegram", command.telegram_id), ("vk", command.vk_id)) if value]
    for system, value in identities:
        lock = int.from_bytes(hashlib.sha256(f"{system}:{value}".encode()).digest()[:8], signed=True)
        await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock})
        exists = await session.scalar(select(ExternalRef.id).where(
            ExternalRef.system == system, ExternalRef.entity_type == "user",
            ExternalRef.external_id == value))
        if exists:
            raise HTTPException(409, f"{system} identity is already linked to another user")
    user = User(name=command.name, timezone=command.timezone, role=command.role, status=command.status)
    session.add(user)
    try:
        await session.flush()
        for system, value in identities:
            session.add(ExternalRef(system=system, entity_type="user", external_id=value, user_id=user.id))
        session.add(AuditEvent(actor_id=actor.id, action="admin:user_create", subject_id=user.id))
        await session.flush()
    except IntegrityError:
        raise HTTPException(409, "User identity is already linked") from None
    created = await session.scalar(
        select(User).options(selectinload(User.external_refs)).where(User.id == user.id))
    if not created:
        raise HTTPException(500, "User was not created")
    return _user_out(created)


@router.get("/stats", response_model=AdminStats)
async def admin_stats(session: Session, uid: UserId):
    await require_admin(session, uid)
    now = datetime.now(UTC)

    async def count(model, *conditions) -> int:
        return int(await session.scalar(select(func.count()).select_from(model).where(*conditions)) or 0)

    status_rows = dict((await session.execute(
        select(User.status, func.count(User.id)).group_by(User.status))).all())
    role_rows = dict((await session.execute(
        select(User.role, func.count(User.id)).group_by(User.role))).all())
    has_journal = await session.scalar(text(
        "SELECT to_regprocedure('admin_journal_totals(timestamptz)') IS NOT NULL"))
    if has_journal:
        journal = (await session.execute(text(
            "SELECT * FROM admin_journal_totals(:since)"
        ), {"since": now - timedelta(days=7)})).mappings().one()
    else:
        week = now - timedelta(days=7)
        journal = {
            "trainings": await count(TrainingSession),
            "active": await count(TrainingSession, TrainingSession.status == "active"),
            "completed": await count(TrainingSession, TrainingSession.status == "completed"),
            "recent_trainings": await count(TrainingSession, TrainingSession.created_at >= week),
            "ascents": await count(RouteAttempt, RouteAttempt.reached_top.is_(True),
                                   RouteAttempt.is_test.is_(False)),
            "recent_ascents": await count(RouteAttempt, RouteAttempt.reached_top.is_(True),
                                          RouteAttempt.is_test.is_(False),
                                          RouteAttempt.created_at >= week),
        }
    feedback_rows = dict((await session.execute(
        select(Feedback.status, func.count(Feedback.id)).group_by(Feedback.status))).all())
    users_total = sum(status_rows.values())
    return AdminStats(
        users={
            "total": users_total,
            "active": int(status_rows.get("active", 0)),
            "pending_approval": int(status_rows.get("pending_approval", 0)),
            "blocked": int(status_rows.get("blocked", 0)),
            "admins": int(role_rows.get("admin", 0)),
            "new_7d": await count(User, User.created_at >= now - timedelta(days=7)),
            "new_30d": await count(User, User.created_at >= now - timedelta(days=30)),
        },
        trainings={
            "total": journal["trainings"],
            "active": journal["active"],
            "completed": journal["completed"],
            "last_7d": journal["recent_trainings"],
        },
        ascents={
            "total": journal["ascents"],
            "last_7d": journal["recent_ascents"],
        },
        photos={"total": await count(TrainingPhoto)},
        feedback={
            "total": sum(feedback_rows.values()),
            "new": int(feedback_rows.get("new", 0)),
            "last_7d": await count(Feedback, Feedback.created_at >= now - timedelta(days=7)),
        },
        catalog={
            "locations": await count(Location),
            "sections": await count(Section),
            "routes": await count(Route),
        },
    )


@router.get("/feedback", response_model=AdminFeedbackPage)
async def list_feedback(
    session: Session, uid: UserId,
    status: FeedbackStatus | None = None,
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=20, ge=1, le=100),
):
    await require_admin(session, uid)
    conditions = [Feedback.status == status] if status else []
    total = await session.scalar(select(func.count(Feedback.id)).where(*conditions)) or 0
    rows = (await session.execute(
        select(Feedback, User.name)
        .outerjoin(User, User.id == Feedback.user_id)
        .where(*conditions)
        .order_by(Feedback.created_at.desc(), Feedback.id.desc())
        .offset(offset).limit(limit)
    )).all()
    return AdminFeedbackPage(
        items=[AdminFeedbackOut(
            id=item.id, user_id=item.user_id, user_name=name, kind=item.kind,
            message=item.message, contact=item.contact, page=item.page,
            status=item.status, created_at=item.created_at) for item, name in rows],
        total=int(total), offset=offset, limit=limit)


@router.patch("/feedback/{feedback_id}", response_model=AdminFeedbackOut)
async def update_feedback(feedback_id: str, command: FeedbackPatch, session: Session, uid: UserId):
    actor = await require_admin(session, uid)
    item = await session.scalar(select(Feedback).where(Feedback.id == feedback_id).with_for_update())
    if not item:
        raise HTTPException(404, "Feedback not found")
    item.status = command.status
    item.updated_at = datetime.now(UTC)
    session.add(AuditEvent(actor_id=actor.id, action="admin:feedback_status", subject_id=item.id))
    user_name = await session.scalar(select(User.name).where(User.id == item.user_id)) if item.user_id else None
    return AdminFeedbackOut(
        id=item.id, user_id=item.user_id, user_name=user_name, kind=item.kind,
        message=item.message, contact=item.contact, page=item.page,
        status=item.status, created_at=item.created_at)
