"""Authentication domain logic: users, sessions, tokens, lockout."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.deps import Principal, RequestMeta
from app.core.email import enqueue_email
from app.core.errors import Conflict, Forbidden, Unauthorized, ValidationFailed
from app.core.rbac import ROLE_LABELS, Role, permissions_for
from app.core.security import (
    create_access_token,
    generate_token,
    hash_password,
    hash_token,
    needs_rehash,
    password_problems,
    verify_password,
)
from app.modules.audit import service as audit
from app.modules.auth.models import AuthToken, User, UserSession
from app.modules.auth.schemas import MembershipOut, MeOut, UserOut
from app.modules.orgs.models import Membership, Organization

VERIFY_TTL = timedelta(hours=24)
RESET_TTL = timedelta(hours=1)
# Constant dummy hash so that unknown-email logins take as long as real ones (user enumeration defence).
_DUMMY_HASH = hash_password("dummy-password-for-timing-equalisation")


def now() -> datetime:
    return datetime.now(UTC)


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        timezone=user.timezone,
        email_verified=user.email_verified_at is not None,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


async def me(db: AsyncSession, user: User) -> MeOut:
    rows = (
        await db.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.org_id)
            .where(Membership.user_id == user.id, Organization.status != "deleted")
            .order_by(Organization.name)
        )
    ).all()
    return MeOut(
        user=user_out(user),
        memberships=[
            MembershipOut(
                org_id=o.id,
                org_name=o.name,
                org_slug=o.slug,
                org_status=o.status,
                role=m.role,
                role_label=ROLE_LABELS[Role(m.role)],
                permissions=permissions_for(m.role),
            )
            for m, o in rows
        ],
    )


def _check_password(password: str, email: str) -> None:
    problems = password_problems(password, email)
    if problems:
        raise ValidationFailed(problems[0], details={"problems": problems})


async def _issue_token(db: AsyncSession, user: User, kind: str, ttl: timedelta) -> str:
    raw = generate_token()
    # Invalidate earlier unused tokens of the same kind.
    await db.execute(
        update(AuthToken)
        .where(AuthToken.user_id == user.id, AuthToken.kind == kind, AuthToken.used_at.is_(None))
        .values(used_at=now())
    )
    db.add(
        AuthToken(
            user_id=user.id, kind=kind, token_hash=hash_token(raw), created_at=now(), expires_at=now() + ttl
        )
    )
    return raw


async def _consume_token(db: AsyncSession, raw: str, kind: str) -> User:
    token = (
        await db.execute(
            select(AuthToken).where(AuthToken.token_hash == hash_token(raw), AuthToken.kind == kind)
        )
    ).scalar_one_or_none()
    if token is None or token.used_at is not None or token.expires_at < now():
        raise ValidationFailed("This link is invalid or has expired", code="invalid_token")
    token.used_at = now()
    user = await db.get(User, token.user_id)
    if user is None or not user.is_active:
        raise ValidationFailed("This link is invalid or has expired", code="invalid_token")
    return user


async def send_verification(db: AsyncSession, user: User) -> None:
    raw = await _issue_token(db, user, "email_verify", VERIFY_TTL)
    link = f"{get_settings().frontend_url}/verify-email?token={raw}"
    enqueue_email(
        user.email,
        "Verify your SENTINEL email address",
        f"Hi {user.full_name},\n\nConfirm your email address: {link}\n\nThis link expires in 24 hours.",
    )


async def register(db: AsyncSession, email: str, password: str, full_name: str, meta: RequestMeta) -> User:
    email = email.strip().lower()
    _check_password(password, email)
    if (await db.execute(select(User.id).where(User.email == email))).scalar_one_or_none():
        raise Conflict("An account with this email already exists", code="email_taken")
    user = User(
        email=email,
        password_hash=hash_password(password),
        full_name=full_name.strip(),
        password_changed_at=now(),
    )
    db.add(user)
    await db.flush()
    await send_verification(db, user)
    await audit.record(
        db,
        "user.registered",
        principal=Principal(kind="user", user=user, meta=meta),
        resource_type="user",
        resource_id=user.id,
        summary=f"{email} registered",
    )
    return user


async def create_session(db: AsyncSession, user: User, meta: RequestMeta) -> tuple[str, str, UserSession]:
    s = get_settings()
    refresh = generate_token(48)
    session = UserSession(
        user_id=user.id,
        refresh_token_hash=hash_token(refresh),
        user_agent=meta.user_agent,
        ip_address=meta.ip,
        created_at=now(),
        last_used_at=now(),
        expires_at=now() + timedelta(days=s.refresh_token_ttl_days),
    )
    db.add(session)
    await db.flush()
    access, _ = create_access_token(user.id, session.id)
    return access, refresh, session


async def login(db: AsyncSession, email: str, password: str, meta: RequestMeta) -> tuple[User, str, str]:
    s = get_settings()
    email = email.strip().lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        verify_password(password, _DUMMY_HASH)
        raise Unauthorized("Invalid email or password", code="invalid_credentials")
    if user.locked_until and user.locked_until > now():
        raise Forbidden(
            "Account temporarily locked after repeated failed logins",
            code="account_locked",
            details={"locked_until": user.locked_until.isoformat()},
        )
    if not user.is_active or not verify_password(password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= s.login_max_failures:
            user.locked_until = now() + timedelta(minutes=s.login_lock_minutes)
            user.failed_login_count = 0
        await audit.record(
            db,
            "auth.login_failed",
            principal=Principal(kind="user", user=user, meta=meta),
            resource_type="user",
            resource_id=user.id,
            summary="Failed login",
        )
        await db.commit()
        raise Unauthorized("Invalid email or password", code="invalid_credentials")
    if s.require_email_verification and user.email_verified_at is None:
        raise Forbidden("Verify your email address before signing in", code="email_not_verified")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now()
    access, refresh, _ = await create_session(db, user, meta)
    await audit.record(
        db,
        "auth.login",
        principal=Principal(kind="user", user=user, meta=meta),
        resource_type="user",
        resource_id=user.id,
        summary="Signed in",
    )
    return user, access, refresh


async def refresh(db: AsyncSession, raw: str, meta: RequestMeta) -> tuple[User, str, str]:
    h = hash_token(raw)
    session = (
        await db.execute(select(UserSession).where(UserSession.refresh_token_hash == h))
    ).scalar_one_or_none()
    if session is None:
        # Re-use of an already rotated token: treat as theft and revoke that session.
        reused = (
            await db.execute(select(UserSession).where(UserSession.previous_token_hash == h))
        ).scalar_one_or_none()
        if reused is not None and reused.revoked_at is None:
            reused.revoked_at, reused.revoked_reason = now(), "refresh_token_reuse"
            await audit.record(
                db,
                "auth.refresh_token_reuse",
                actor_type="system",
                resource_type="session",
                resource_id=reused.id,
                summary="Refresh token reuse detected; session revoked",
            )
            await db.commit()
        raise Unauthorized("Session expired", code="session_expired")
    if session.revoked_at is not None or session.expires_at < now():
        raise Unauthorized("Session expired", code="session_expired")
    user = await db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Session expired", code="session_expired")
    new_refresh = generate_token(48)
    session.previous_token_hash = session.refresh_token_hash
    session.refresh_token_hash = hash_token(new_refresh)
    session.last_used_at = now()
    session.ip_address = meta.ip
    access, _ = create_access_token(user.id, session.id)
    return user, access, new_refresh


async def revoke_session(db: AsyncSession, user: User, session_id: uuid.UUID, reason: str = "logout") -> None:
    session = await db.get(UserSession, session_id)
    if session is None or session.user_id != user.id:
        return
    if session.revoked_at is None:
        session.revoked_at, session.revoked_reason = now(), reason


async def revoke_all_sessions(
    db: AsyncSession, user: User, *, except_id: uuid.UUID | None = None, reason: str = "password_change"
) -> None:
    stmt = update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
    if except_id:
        stmt = stmt.where(UserSession.id != except_id)
    await db.execute(stmt.values(revoked_at=now(), revoked_reason=reason))


async def change_password(db: AsyncSession, principal: Principal, current: str, new: str) -> None:
    user = principal.user
    if not verify_password(current, user.password_hash):
        raise ValidationFailed("Current password is incorrect", code="invalid_password")
    _check_password(new, user.email)
    user.password_hash = hash_password(new)
    user.password_changed_at = now()
    await revoke_all_sessions(db, user, except_id=principal.session_id)
    await audit.record(
        db,
        "auth.password_changed",
        principal=principal,
        resource_type="user",
        resource_id=user.id,
        summary="Password changed; other sessions revoked",
    )


async def verify_email(db: AsyncSession, raw: str) -> User:
    user = await _consume_token(db, raw, "email_verify")
    if user.email_verified_at is None:
        user.email_verified_at = now()
    await audit.record(
        db,
        "auth.email_verified",
        actor_type="user",
        actor_label=user.email,
        resource_type="user",
        resource_id=user.id,
        summary="Email verified",
    )
    return user


async def forgot_password(db: AsyncSession, email: str) -> None:
    user = (await db.execute(select(User).where(User.email == email.strip().lower()))).scalar_one_or_none()
    if user is None or not user.is_active:
        return  # do not reveal whether the account exists
    raw = await _issue_token(db, user, "password_reset", RESET_TTL)
    link = f"{get_settings().frontend_url}/reset-password?token={raw}"
    enqueue_email(
        user.email,
        "Reset your SENTINEL password",
        f"Hi {user.full_name},\n\nReset your password: {link}\n\nThis link expires in 1 hour. "
        "If you did not request this, ignore this email.",
    )


async def reset_password(db: AsyncSession, raw: str, new_password: str) -> None:
    user = await _consume_token(db, raw, "password_reset")
    _check_password(new_password, user.email)
    user.password_hash = hash_password(new_password)
    user.password_changed_at = now()
    user.failed_login_count, user.locked_until = 0, None
    if user.email_verified_at is None:
        user.email_verified_at = now()  # possession of the mailbox was just proven
    await revoke_all_sessions(db, user, reason="password_reset")
    await audit.record(
        db,
        "auth.password_reset",
        actor_type="user",
        actor_label=user.email,
        resource_type="user",
        resource_id=user.id,
        summary="Password reset; all sessions revoked",
    )
