"""Public feedback intake; browsing and triage live in the admin API."""
import hashlib
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import authenticate
from app.config import get_settings
from app.db import get_control_session
from app.public_models import Feedback
from app.web_auth import SESSION_COOKIE

router = APIRouter(prefix="/api/v1", tags=["feedback"])
Control = Annotated[AsyncSession, Depends(get_control_session, scope="function")]
RATE_LIMIT_PER_HOUR = 5


def client_ip(request: Request) -> str:
    """Nginx overwrites X-Real-IP; direct clients fall back to the socket peer."""
    forwarded = request.headers.get("x-real-ip", "")
    for value in (forwarded, request.client.host if request.client else ""):
        try:
            return str(ip_address(value))
        except ValueError:
            continue
    return ""


class FeedbackCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["idea", "bug", "other"] = "other"
    message: str = Field(min_length=5, max_length=4000)
    contact: str | None = Field(default=None, max_length=200)
    page: str | None = Field(default=None, max_length=200)


@router.post("/feedback", status_code=201)
async def create_feedback(command: FeedbackCreate, request: Request, session: Control):
    # The browser cookie is SameSite=Lax, so a cross-site POST cannot attach a
    # victim's session. Feedback itself is low-risk and needs no CSRF token.
    user_id = None
    token = request.cookies.get(SESSION_COOKIE, "")
    if token:
        try:
            auth = await authenticate(session, f"Bearer {token}")
        except HTTPException:
            auth = None
        if auth and auth.channel == "web":
            user_id = auth.user_id

    host = client_ip(request)
    ip_hash = None
    if host:
        salt = get_settings().internal_api_key.get_secret_value()
        ip_hash = hashlib.sha256((salt + "|" + host).encode()).hexdigest()
        # Serialize the count and insert across API workers for this address.
        lock_id = int.from_bytes(bytes.fromhex(ip_hash[:16]), "big", signed=True)
        await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_id})
        since = datetime.now(UTC) - timedelta(hours=1)
        recent = await session.scalar(select(func.count(Feedback.id)).where(
            Feedback.ip_hash == ip_hash, Feedback.created_at >= since)) or 0
        if recent >= RATE_LIMIT_PER_HOUR:
            raise HTTPException(429, "Слишком много сообщений. Попробуйте позже.")

    item = Feedback(user_id=user_id, kind=command.kind, message=command.message,
                    contact=command.contact or None, page=command.page or None,
                    ip_hash=ip_hash, status="new")
    session.add(item)
    await session.flush()
    return {"id": item.id}
