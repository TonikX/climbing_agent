"""VK ID registration, login and explicit linking from a web session."""
import base64
import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert

from app.auth import authenticate, hash_token
from app.config import get_settings
from app.models import ExternalRef, User, WebLoginState
from app.web_auth import (Control, LOGIN_SECONDS, SESSION_COOKIE, check_browser_request,
                          issue_web_session, set_cookie, web_origin)

router = APIRouter(prefix="/api/v1/auth/vk", tags=["web authentication"])
ISSUER = "https://id.vk.ru"
CALLBACK = "/api/v1/auth/vk/callback"
COOKIE = "__Host-climbing_vk_login"
LOGIN = "login"


def vk_enabled():
    try:
        web_origin()
    except HTTPException:
        return False
    return bool(re.fullmatch(r"[1-9][0-9]{0,19}", get_settings().vk_id_client_id))


def vk_refs():
    return select(ExternalRef).where(ExternalRef.system == "vk", ExternalRef.entity_type == "user")


async def browser_session(request, session, *, mutation=False):
    token = request.cookies.get(SESSION_COOKIE, "")
    auth = await authenticate(session, f"Bearer {token}")
    if auth.channel != "web":
        raise HTTPException(401, "Browser session required")
    if mutation:
        check_browser_request(request, token)
    return auth


async def begin(request, session, binding):
    if not vk_enabled():
        raise HTTPException(503, "VK ID login is not configured")
    now = datetime.now(UTC)
    state, browser, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    previous = request.cookies.get(COOKIE, "")
    await session.execute(delete(WebLoginState).where(WebLoginState.expires_at <= now))
    if previous and len(previous) <= 200:
        await session.execute(delete(WebLoginState).where(WebLoginState.browser_hash == hash_token("vk:" + previous)))
    # Separate provider namespace. For linking, the nonce slot carries the initiating session hash.
    session.add(WebLoginState(state_hash=hash_token("vk:" + state), browser_hash=hash_token("vk:" + browser),
        verifier=verifier, nonce=binding, expires_at=now + timedelta(seconds=LOGIN_SECONDS)))
    await session.flush()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    url = ISSUER + "/authorize?" + urlencode({"response_type": "code", "client_id": get_settings().vk_id_client_id,
        "redirect_uri": web_origin() + CALLBACK, "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256"})
    response = RedirectResponse(url, status_code=302) if binding == LOGIN else JSONResponse({"url": url})
    set_cookie(response, COOKIE, browser, LOGIN_SECONDS)
    response.headers.update({"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return response


@router.get("/start")
async def start(request: Request, session: Control):
    return await begin(request, session, LOGIN)


@router.get("/link")
async def link_status(request: Request, session: Control):
    auth = await browser_session(request, session)
    return {"linked": bool(await session.scalar(vk_refs().where(ExternalRef.user_id == auth.user_id)))}


@router.post("/link")
async def link(request: Request, session: Control):
    auth = await browser_session(request, session, mutation=True)
    return await begin(request, session, auth.token_hash)


def finish(*, linking=False, error=None):
    query = {"page": "profile"} if linking else {}
    if error:
        query["auth_error"] = error
    response = RedirectResponse(web_origin() + "/" + ("?" + urlencode(query) if query else ""), status_code=303)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
    response.headers.update({"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return response


async def exchange_identity(code, device_id, state, verifier):
    client_id = get_settings().vk_id_client_id
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        reply = await client.post(ISSUER + "/oauth2/auth", params={
            "client_id": client_id, "grant_type": "authorization_code", "redirect_uri": web_origin() + CALLBACK,
            "device_id": device_id, "state": state, "code_verifier": verifier,
        }, data={"code": code})
        reply.raise_for_status()
        tokens = reply.json()
        if tokens.get("error") or tokens.get("state") != state:
            raise ValueError("VK rejected code exchange")
        reply = await client.post(ISSUER + "/oauth2/user_info", params={"client_id": client_id},
                                  data={"access_token": tokens["access_token"]})
        reply.raise_for_status()
        profile = reply.json()
        user_id = str(profile["user"]["user_id"])
        if (profile.get("error") or not re.fullmatch(r"[1-9][0-9]{0,19}", user_id)
                or str(tokens.get("user_id")) != user_id):
            raise ValueError("VK identity mismatch")
        return user_id


@router.get("/callback")
async def callback(request: Request, session: Control):
    if not vk_enabled():
        raise HTTPException(503, "VK ID login is not configured")
    state, browser = request.query_params.get("state", ""), request.cookies.get(COOKIE, "")
    if not state or not browser or len(state) > 200 or len(browser) > 200:
        return finish(error="expired")
    row = (await session.execute(delete(WebLoginState).where(
        WebLoginState.state_hash == hash_token("vk:" + state),
        WebLoginState.browser_hash == hash_token("vk:" + browser),
        WebLoginState.expires_at > datetime.now(UTC),
    ).returning(WebLoginState.verifier, WebLoginState.nonce))).first()
    if not row:
        return finish(error="expired")
    linking = row.nonce != LOGIN
    if request.query_params.get("error"):
        return finish(linking=linking, error="cancelled")
    code, device_id = request.query_params.get("code", ""), request.query_params.get("device_id", "")
    if not code or not device_id or len(code) > 2048 or len(device_id) > 300:
        return finish(linking=linking, error="vk_failed")
    if linking:
        try:
            auth = await browser_session(request, session)
        except HTTPException:
            return finish(error="expired")
        if not secrets.compare_digest(auth.token_hash, row.nonce):
            return finish(linking=True, error="expired")
    try:
        vk_id = await exchange_identity(code, device_id, state, row.verifier)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return finish(linking=linking, error="vk_failed")
    # Serialize first registration and explicit linking for the same VK identity.
    lock_id = int.from_bytes(hashlib.sha256(f"vk:{vk_id}".encode()).digest()[:8], signed=True)
    await session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": lock_id})
    if linking:
        # Lock the journal owner to serialize links to the same journal.
        owner = await session.scalar(select(User).where(User.id == auth.user_id).with_for_update())
        if not owner or owner.status != "active":
            return finish(error="approval")
        existing = await session.scalar(vk_refs().where(ExternalRef.user_id == owner.id))
        if existing:
            return finish(linking=True, error=None if existing.external_id == vk_id else "vk_conflict")
        linked = await session.scalar(insert(ExternalRef).values(system="vk", entity_type="user", external_id=vk_id,
            user_id=owner.id).on_conflict_do_nothing(constraint="uq_external_identity").returning(ExternalRef.id))
        return finish(linking=True, error=None if linked else "vk_conflict")
    user = await session.scalar(select(User).join(ExternalRef, ExternalRef.user_id == User.id).where(
        ExternalRef.system == "vk", ExternalRef.entity_type == "user", ExternalRef.external_id == vk_id).with_for_update())
    if not user:
        user = User(name="Скалолаз", status="active", role="user")
        session.add(user)
        await session.flush()
        session.add(ExternalRef(system="vk", entity_type="user", external_id=vk_id, user_id=user.id))
    elif user.status != "active":
        return finish(error="vk_access_denied")
    return await issue_web_session(session, request, user.id, finish())
