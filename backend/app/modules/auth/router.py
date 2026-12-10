from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Request, Response
from sqlalchemy import select

from app.core import ratelimit
from app.core.config import get_settings
from app.core.deps import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    DB,
    REFRESH_COOKIE,
    CurrentPrincipal,
    request_meta,
)
from app.core.errors import NotFound, Unauthorized
from app.core.security import generate_token
from app.modules.auth import service
from app.modules.auth.models import UserSession
from app.modules.auth.schemas import (
    ChangePasswordIn,
    EmailIn,
    LoginIn,
    MeOut,
    MessageOut,
    RegisterIn,
    ResetPasswordIn,
    SessionOut,
    TokenIn,
    UpdateProfileIn,
)

router = APIRouter(prefix="/auth", tags=["auth"])
REFRESH_PATH = "/api/v1/auth"


def set_auth_cookies(response: Response, access: str, refresh: str) -> None:
    s = get_settings()
    common: dict[str, Any] = {"secure": s.cookie_secure, "samesite": "lax", "domain": s.cookie_domain}
    response.set_cookie(
        ACCESS_COOKIE, access, httponly=True, path="/", max_age=s.access_token_ttl_minutes * 60, **common
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        httponly=True,
        path=REFRESH_PATH,
        max_age=int(timedelta(days=s.refresh_token_ttl_days).total_seconds()),
        **common,
    )
    response.set_cookie(
        CSRF_COOKIE,
        generate_token(24),
        httponly=False,
        path="/",
        max_age=int(timedelta(days=s.refresh_token_ttl_days).total_seconds()),
        **common,
    )


def clear_auth_cookies(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(ACCESS_COOKIE, path="/", domain=s.cookie_domain)
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH, domain=s.cookie_domain)
    response.delete_cookie(CSRF_COOKIE, path="/", domain=s.cookie_domain)


@router.post("/register", response_model=MeOut, status_code=201)
async def register(body: RegisterIn, request: Request, response: Response, db: DB) -> MeOut:
    meta = request_meta(request)
    await ratelimit.enforce(
        f"register:{meta.ip}", get_settings().rate_limit_register_per_ip, 3600, "registrations"
    )
    user = await service.register(db, body.email, body.password, body.full_name, meta)
    if not get_settings().require_email_verification:
        access, refresh, _ = await service.create_session(db, user, meta)
        set_auth_cookies(response, access, refresh)
    await db.commit()
    return await service.me(db, user)


@router.post("/login", response_model=MeOut)
async def login(body: LoginIn, request: Request, response: Response, db: DB) -> MeOut:
    meta = request_meta(request)
    s = get_settings()
    await ratelimit.enforce(f"login-ip:{meta.ip}", s.rate_limit_login_per_ip, 60, "login attempts")
    await ratelimit.enforce(f"login-email:{body.email.lower()}", 10, 300, "login attempts")
    user, access, refresh = await service.login(db, body.email, body.password, meta)
    await db.commit()
    set_auth_cookies(response, access, refresh)
    return await service.me(db, user)


@router.post("/refresh", response_model=MessageOut)
async def refresh(request: Request, response: Response, db: DB) -> MessageOut:
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise Unauthorized("Session expired", code="session_expired")
    _, access, new_refresh = await service.refresh(db, raw, request_meta(request))
    await db.commit()
    set_auth_cookies(response, access, new_refresh)
    return MessageOut(message="refreshed")


@router.post("/logout", response_model=MessageOut)
async def logout(principal: CurrentPrincipal, response: Response, db: DB) -> MessageOut:
    if principal.session_id:
        await service.revoke_session(db, principal.user, principal.session_id)
        await db.commit()
    clear_auth_cookies(response)
    return MessageOut(message="signed out")


@router.get("/me", response_model=MeOut)
async def get_me(principal: CurrentPrincipal, db: DB) -> MeOut:
    return await service.me(db, principal.user)


@router.patch("/me", response_model=MeOut)
async def update_me(body: UpdateProfileIn, principal: CurrentPrincipal, db: DB) -> MeOut:
    user = principal.user
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    if body.timezone is not None:
        user.timezone = body.timezone
    await db.commit()
    return await service.me(db, user)


@router.post("/me/password", response_model=MessageOut)
async def change_password(body: ChangePasswordIn, principal: CurrentPrincipal, db: DB) -> MessageOut:
    await service.change_password(db, principal, body.current_password, body.new_password)
    await db.commit()
    return MessageOut(message="Password changed. Other sessions were signed out.")


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(principal: CurrentPrincipal, db: DB) -> list[SessionOut]:
    rows = (
        await db.execute(
            select(UserSession)
            .where(
                UserSession.user_id == principal.user.id,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > service.now(),
            )
            .order_by(UserSession.last_used_at.desc())
        )
    ).scalars()
    return [
        SessionOut(
            id=s.id,
            user_agent=s.user_agent,
            ip_address=s.ip_address,
            created_at=s.created_at,
            last_used_at=s.last_used_at,
            expires_at=s.expires_at,
            current=s.id == principal.session_id,
        )
        for s in rows
    ]


@router.delete("/sessions/{session_id}", response_model=MessageOut)
async def revoke_session(session_id: uuid.UUID, principal: CurrentPrincipal, db: DB) -> MessageOut:
    session = await db.get(UserSession, session_id)
    if session is None or session.user_id != principal.user.id:
        raise NotFound("Session not found")
    await service.revoke_session(db, principal.user, session_id, reason="revoked_by_user")
    await db.commit()
    return MessageOut(message="Session revoked")


@router.post("/verify-email", response_model=MessageOut)
async def verify_email(body: TokenIn, db: DB) -> MessageOut:
    await service.verify_email(db, body.token)
    await db.commit()
    return MessageOut(message="Email verified")


@router.post("/resend-verification", response_model=MessageOut)
async def resend_verification(principal: CurrentPrincipal, db: DB) -> MessageOut:
    await ratelimit.enforce(f"verify-mail:{principal.user.id}", 5, 3600, "verification emails")
    if principal.user.email_verified_at is None:
        await service.send_verification(db, principal.user)
        await db.commit()
    return MessageOut(message="If your email is unverified, a new link has been sent")


@router.post("/forgot-password", response_model=MessageOut)
async def forgot_password(body: EmailIn, request: Request, db: DB) -> MessageOut:
    meta = request_meta(request)
    await ratelimit.enforce(f"forgot-ip:{meta.ip}", 10, 3600, "password reset requests")
    await ratelimit.enforce(f"forgot-email:{body.email.lower()}", 3, 3600, "password reset requests")
    await service.forgot_password(db, body.email)
    await db.commit()
    return MessageOut(message="If an account exists for that email, a reset link has been sent")


@router.post("/reset-password", response_model=MessageOut)
async def reset_password(body: ResetPasswordIn, request: Request, db: DB) -> MessageOut:
    await ratelimit.enforce(f"reset-ip:{request_meta(request).ip}", 20, 3600, "password reset attempts")
    await service.reset_password(db, body.token, body.new_password)
    await db.commit()
    return MessageOut(message="Password updated. Sign in with your new password.")
