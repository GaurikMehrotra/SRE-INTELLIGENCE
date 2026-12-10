"""Authentication, tenant context and permission dependencies."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, Path, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ratelimit
from app.core.config import get_settings
from app.core.db import get_db, set_session_tenant
from app.core.errors import Forbidden, NotFound, Unauthorized
from app.core.rbac import P, Role, has_permission
from app.core.security import constant_time_equals, decode_access_token, hash_token, parse_api_key

ACCESS_COOKIE = "sentinel_access"
REFRESH_COOKIE = "sentinel_refresh"
CSRF_COOKIE = "sentinel_csrf"
CSRF_HEADER = "x-csrf-token"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass
class RequestMeta:
    ip: str | None
    user_agent: str | None
    request_id: str | None


@dataclass
class Principal:
    kind: str  # "user" | "api_key"
    user: Any = None  # auth.models.User (None for API keys)
    api_key: Any = None  # admin.models.ApiKey (None for users)
    session_id: uuid.UUID | None = None
    meta: RequestMeta = field(default_factory=lambda: RequestMeta(None, None, None))

    @property
    def actor_id(self) -> uuid.UUID:
        return self.user.id if self.user is not None else self.api_key.id

    @property
    def user_id(self) -> uuid.UUID | None:
        return self.user.id if self.user is not None else None

    @property
    def label(self) -> str:
        if self.user is not None:
            return self.user.full_name or self.user.email
        return f"API key {self.api_key.name}"


@dataclass
class TenantContext:
    org: Any  # orgs.models.Organization
    principal: Principal
    role: Role
    db: AsyncSession
    membership_id: uuid.UUID | None = None

    @property
    def org_id(self) -> uuid.UUID:
        return self.org.id

    @property
    def user_id(self) -> uuid.UUID | None:
        return self.principal.user_id

    def can(self, permission: P | str) -> bool:
        return has_permission(self.role, permission)

    def require(self, permission: P | str) -> None:
        if not self.can(permission):
            raise Forbidden(f"Missing permission: {permission}", details={"permission": str(permission)})


def request_meta(request: Request) -> RequestMeta:
    fwd = request.headers.get("x-forwarded-for")
    ip = fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else None)
    return RequestMeta(
        ip=ip,
        user_agent=(request.headers.get("user-agent") or "")[:400],
        request_id=getattr(request.state, "request_id", None),
    )


async def _principal_from_api_key(db: AsyncSession, raw: str, meta: RequestMeta) -> Principal:
    from app.modules.admin.models import ApiKey

    prefix = parse_api_key(raw)
    if prefix is None:
        raise Unauthorized("Invalid API key")
    set_session_tenant(db, None, bypass_rls=True)
    key = (await db.execute(select(ApiKey).where(ApiKey.prefix == prefix))).scalar_one_or_none()
    now = datetime.now(UTC)
    if (
        key is None
        or not constant_time_equals(key.key_hash, hash_token(raw))
        or key.revoked_at is not None
        or (key.expires_at is not None and key.expires_at < now)
    ):
        await db.rollback()
        set_session_tenant(db, None)
        raise Unauthorized("Invalid API key")
    if key.last_used_at is None or (now - key.last_used_at).total_seconds() > 60:
        key.last_used_at = now
    await db.commit()
    set_session_tenant(db, None)
    return Principal(kind="api_key", api_key=key, meta=meta)


async def get_principal(request: Request, db: Annotated[AsyncSession, Depends(get_db)]) -> Principal:
    from app.modules.auth.models import User, UserSession

    meta = request_meta(request)
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return await _principal_from_api_key(db, auth[7:].strip(), meta)

    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise Unauthorized("Authentication required")
    payload = decode_access_token(token)
    if payload is None:
        raise Unauthorized("Session expired", code="token_expired")
    if request.method in UNSAFE_METHODS:
        csrf_cookie = request.cookies.get(CSRF_COOKIE, "")
        csrf_header = request.headers.get(CSRF_HEADER, "")
        if not csrf_cookie or not constant_time_equals(csrf_cookie, csrf_header):
            raise Forbidden("CSRF token missing or invalid", code="csrf_failed")
    user = await db.get(User, uuid.UUID(payload["sub"]))
    session = await db.get(UserSession, uuid.UUID(payload["sid"]))
    if user is None or not user.is_active or session is None or session.revoked_at is not None:
        raise Unauthorized("Session is no longer valid", code="token_expired")
    return Principal(kind="user", user=user, session_id=session.id, meta=meta)


async def get_current_user_principal(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
    if principal.kind != "user":
        raise Forbidden("This endpoint requires a user session")
    return principal


async def get_tenant(
    request: Request,
    org_id: Annotated[uuid.UUID, Path()],
    principal: Annotated[Principal, Depends(get_principal)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TenantContext:
    from app.modules.orgs.models import Membership, Organization, OrgQuota

    org = await db.get(Organization, org_id)
    if org is None or org.status == "deleted":
        raise NotFound("Organization not found")
    membership_id: uuid.UUID | None = None
    if principal.kind == "api_key":
        if principal.api_key.org_id != org_id:
            raise NotFound("Organization not found")
        role = Role(principal.api_key.role)
    else:
        membership = (
            await db.execute(
                select(Membership).where(Membership.org_id == org_id, Membership.user_id == principal.user_id)
            )
        ).scalar_one_or_none()
        if membership is None:
            raise NotFound("Organization not found")
        role, membership_id = Role(membership.role), membership.id
    if org.status == "pending_deletion" and request.method in UNSAFE_METHODS and role != Role.OWNER:
        raise Forbidden("Organization is pending deletion and is read-only", code="org_pending_deletion")

    # End the identity transaction and bind the session to the tenant (RLS) for everything that follows.
    await db.commit()
    set_session_tenant(db, org_id)
    quota = await db.get(OrgQuota, org_id)
    limit = quota.api_rate_limit_per_minute if quota else get_settings().rate_limit_default_per_user
    await ratelimit.enforce(f"api:{org_id}:{principal.actor_id}", limit, 60)
    return TenantContext(org=org, principal=principal, role=role, db=db, membership_id=membership_id)


Tenant = Annotated[TenantContext, Depends(get_tenant)]
CurrentPrincipal = Annotated[Principal, Depends(get_current_user_principal)]
DB = Annotated[AsyncSession, Depends(get_db)]


def require(permission: P):
    """Dependency factory: resolve the tenant context and require a permission."""

    async def _dep(ctx: Tenant) -> TenantContext:
        ctx.require(permission)
        return ctx

    return Depends(_dep)
