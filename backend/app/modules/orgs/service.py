"""Organisations, memberships, invitations, teams, policies and per-org counters."""

from __future__ import annotations

import re
import uuid
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import bind_tenant_now, rows_to_dict
from app.core.deps import Principal, TenantContext
from app.core.email import enqueue_email
from app.core.errors import Conflict, Forbidden, NotFound, QuotaExceeded, ValidationFailed
from app.core.rbac import ROLE_LABELS, Role, permissions_for
from app.core.security import generate_token, hash_token
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.orgs.models import (
    DEFAULT_ORG_SETTINGS,
    Invitation,
    Membership,
    Organization,
    OrgCounter,
    OrgQuota,
    RetentionPolicy,
    Team,
    TeamMember,
)
from app.modules.orgs.schemas import (
    AlertPolicy,
    IncidentPolicy,
    InvitationOut,
    MemberOut,
    OrgOut,
    PoliciesOut,
    TeamMemberOut,
    TeamOut,
)

RESERVED_SLUGS = {
    "login",
    "register",
    "logout",
    "api",
    "orgs",
    "org",
    "new",
    "settings",
    "profile",
    "verify-email",
    "reset-password",
    "forgot-password",
    "accept-invite",
    "admin",
    "static",
    "_next",
    "health",
    "metrics",
}
INVITE_TTL = timedelta(days=7)


def now() -> datetime:
    return datetime.now(UTC)


_ORG_CREATE_ATTEMPTS = 5


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:60]
    return slug if len(slug) >= 3 else f"{slug}-org".strip("-")


def org_out(org: Organization, role: str | None = None) -> OrgOut:
    out = OrgOut.model_validate(org)
    if role:
        out.role, out.permissions = role, permissions_for(role)
    return out


async def next_counter(db: AsyncSession, org_id: uuid.UUID, name: str) -> int:
    stmt = (
        pg_insert(OrgCounter)
        .values(org_id=org_id, name=name, value=1)
        .on_conflict_do_update(
            index_elements=[OrgCounter.org_id, OrgCounter.name], set_={"value": OrgCounter.value + 1}
        )
        .returning(OrgCounter.value)
    )
    return int((await db.execute(stmt)).scalar_one())


def org_settings(org: Organization) -> dict[str, Any]:
    merged = deepcopy(DEFAULT_ORG_SETTINGS)
    for key, value in (org.settings or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key].update(value)
        else:
            merged[key] = value
    return merged


def incident_policy(org: Organization) -> IncidentPolicy:
    return IncidentPolicy(**org_settings(org)["incident_policy"])


def alert_policy(org: Organization) -> AlertPolicy:
    return AlertPolicy(**org_settings(org)["alert_policy"])


async def create_org(
    db: AsyncSession,
    principal: Principal,
    name: str,
    slug: str | None,
    *,
    telemetry_tenant: str | None = None,
) -> Organization:
    base = slug or slugify(name)
    if base in RESERVED_SLUGS:
        raise ValidationFailed("This slug is reserved", details={"slug": base})

    async def taken(column: Any, value: str) -> bool:
        return (await db.execute(select(Organization.id).where(column == value))).first() is not None

    n = 1
    for _attempt in range(_ORG_CREATE_ATTEMPTS):
        # Auto-generated slugs (and tenants derived from them) skip ahead to the first free suffix.
        while True:
            candidate = base if n == 1 else f"{base}-{n}"
            tenant = telemetry_tenant or candidate
            slug_taken = await taken(Organization.slug, candidate)
            if slug and slug_taken:
                raise Conflict("Slug is already taken", code="slug_taken")
            tenant_taken = await taken(Organization.telemetry_tenant, tenant)
            if (slug or telemetry_tenant) and tenant_taken:
                raise Conflict("Telemetry tenant is already assigned", code="tenant_taken")
            if not slug_taken and not tenant_taken:
                break
            n += 1
        org = Organization(
            name=name.strip(),
            slug=candidate,
            telemetry_tenant=tenant,
            settings=deepcopy(DEFAULT_ORG_SETTINGS),
            created_by=principal.user_id,
        )
        try:
            # A concurrent request can claim the same slug between the check and the insert; the
            # savepoint keeps the surrounding transaction usable so the next suffix can be tried.
            async with db.begin_nested():
                db.add(org)
                await db.flush()
            break
        except IntegrityError:
            if slug or telemetry_tenant:
                raise Conflict("Slug or telemetry tenant is already taken", code="slug_taken") from None
            n += 1
    else:
        raise Conflict("Could not allocate a unique organization slug; try again", code="slug_taken")
    db.add(Membership(org_id=org.id, user_id=principal.user_id, role=Role.OWNER.value))
    await bind_tenant_now(db, org.id)
    db.add(OrgQuota(org_id=org.id, updated_at=now()))
    db.add(RetentionPolicy(org_id=org.id, updated_at=now()))
    await db.flush()
    from app.modules.alerts.rules import install_default_rules

    await install_default_rules(db, org.id, principal.user_id)
    await audit.record(
        db,
        "org.created",
        principal=principal,
        org_id=org.id,
        resource_type="organization",
        resource_id=org.id,
        summary=f"Organization {org.name} created",
    )
    return org


async def list_user_orgs(db: AsyncSession, user_id: uuid.UUID) -> list[OrgOut]:
    rows = (
        await db.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.org_id == Organization.id)
            .where(Membership.user_id == user_id, Organization.status != "deleted")
            .order_by(Organization.name)
        )
    ).all()
    return [org_out(o, r) for o, r in rows]


async def update_org(ctx: TenantContext, name: str | None, timezone: str | None) -> Organization:
    org = ctx.org
    changes: dict[str, Any] = {}
    if name:
        org.name, changes["name"] = name.strip(), name
    if timezone:
        settings = deepcopy(org.settings or {})
        settings["timezone"] = timezone
        org.settings, changes["timezone"] = settings, timezone
    await audit.record(
        ctx.db,
        "org.updated",
        ctx=ctx,
        resource_type="organization",
        resource_id=org.id,
        summary="Organization settings updated",
        metadata=changes,
    )
    return org


async def get_policies(ctx: TenantContext) -> PoliciesOut:
    return PoliciesOut(incident_policy=incident_policy(ctx.org), alert_policy=alert_policy(ctx.org))


async def update_policies(ctx: TenantContext, body: PoliciesOut) -> PoliciesOut:
    if body.incident_policy.allow_self_approval and ctx.role != Role.OWNER:
        raise Forbidden("Only an Owner can enable self-approval of remediation actions")
    settings = deepcopy(ctx.org.settings or {})
    settings["incident_policy"] = body.incident_policy.model_dump()
    settings["alert_policy"] = body.alert_policy.model_dump()
    ctx.org.settings = settings
    await audit.record(
        ctx.db,
        "org.policies_updated",
        ctx=ctx,
        resource_type="organization",
        resource_id=ctx.org_id,
        summary="Incident and alert policies updated",
        metadata=body.model_dump(),
    )
    return await get_policies(ctx)


async def request_deletion(ctx: TenantContext, confirm_slug: str) -> Organization:
    if confirm_slug != ctx.org.slug:
        raise ValidationFailed("Confirmation does not match the organization slug")
    ctx.org.status = "pending_deletion"
    ctx.org.deletion_requested_at = now()
    ctx.org.deletion_requested_by = ctx.user_id
    await audit.record(
        ctx.db,
        "org.deletion_requested",
        ctx=ctx,
        resource_type="organization",
        resource_id=ctx.org_id,
        summary=f"Deletion requested; data will be purged after {get_settings().org_deletion_grace_days} days",
    )
    return ctx.org


async def cancel_deletion(ctx: TenantContext) -> Organization:
    if ctx.org.status != "pending_deletion":
        raise Conflict("Organization is not pending deletion")
    ctx.org.status, ctx.org.deletion_requested_at, ctx.org.deletion_requested_by = "active", None, None
    await audit.record(
        ctx.db,
        "org.deletion_cancelled",
        ctx=ctx,
        resource_type="organization",
        resource_id=ctx.org_id,
        summary="Deletion cancelled",
    )
    return ctx.org


# --- members -----------------------------------------------------------------------------------------
async def list_members(ctx: TenantContext) -> list[MemberOut]:
    rows = (
        await ctx.db.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.org_id == ctx.org_id)
            .order_by(User.full_name, User.email)
        )
    ).all()
    team_rows = (
        await ctx.db.execute(
            select(TeamMember.user_id, Team.name)
            .join(Team, Team.id == TeamMember.team_id)
            .where(TeamMember.org_id == ctx.org_id)
        )
    ).all()
    teams: dict[uuid.UUID, list[str]] = {}
    for uid, tname in team_rows:
        teams.setdefault(uid, []).append(tname)
    return [
        MemberOut(
            id=m.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=m.role,
            role_label=ROLE_LABELS[Role(m.role)],
            joined_at=m.created_at,
            last_login_at=u.last_login_at,
            teams=sorted(teams.get(u.id, [])),
        )
        for m, u in rows
    ]


async def _owner_count(db: AsyncSession, org_id: uuid.UUID) -> int:
    return int(
        (
            await db.execute(
                select(func.count())
                .select_from(Membership)
                .where(Membership.org_id == org_id, Membership.role == Role.OWNER.value)
            )
        ).scalar_one()
    )


async def _get_membership(ctx: TenantContext, membership_id: uuid.UUID) -> Membership:
    m = await ctx.db.get(Membership, membership_id)
    if m is None or m.org_id != ctx.org_id:
        raise NotFound("Member not found")
    return m


async def change_role(ctx: TenantContext, membership_id: uuid.UUID, role: Role) -> Membership:
    m = await _get_membership(ctx, membership_id)
    if (role == Role.OWNER or m.role == Role.OWNER.value) and ctx.role != Role.OWNER:
        raise Forbidden("Only an Owner can grant or change the Owner role")
    if m.role == Role.OWNER.value and role != Role.OWNER and await _owner_count(ctx.db, ctx.org_id) <= 1:
        raise Conflict("An organization must keep at least one Owner", code="last_owner")
    old = m.role
    m.role = role.value
    await audit.record(
        ctx.db,
        "member.role_changed",
        ctx=ctx,
        resource_type="membership",
        resource_id=m.id,
        summary=f"Role changed from {old} to {role.value}",
        metadata={"user_id": str(m.user_id), "from": old, "to": role.value},
    )
    return m


async def remove_member(ctx: TenantContext, membership_id: uuid.UUID) -> None:
    m = await _get_membership(ctx, membership_id)
    if m.role == Role.OWNER.value:
        if ctx.role != Role.OWNER:
            raise Forbidden("Only an Owner can remove an Owner")
        if await _owner_count(ctx.db, ctx.org_id) <= 1:
            raise Conflict("An organization must keep at least one Owner", code="last_owner")
    await ctx.db.execute(
        delete(TeamMember).where(TeamMember.org_id == ctx.org_id, TeamMember.user_id == m.user_id)
    )
    await ctx.db.delete(m)
    await audit.record(
        ctx.db,
        "member.removed",
        ctx=ctx,
        resource_type="membership",
        resource_id=m.id,
        summary="Member removed",
        metadata={"user_id": str(m.user_id)},
    )


# --- invitations -------------------------------------------------------------------------------------
def invitation_status(inv: Invitation) -> str:
    if inv.accepted_at:
        return "accepted"
    if inv.revoked_at:
        return "revoked"
    if inv.expires_at < now():
        return "expired"
    return "pending"


async def list_invitations(ctx: TenantContext) -> list[InvitationOut]:
    rows = (
        await ctx.db.execute(
            select(Invitation, User.full_name)
            .outerjoin(User, User.id == Invitation.invited_by)
            .where(Invitation.org_id == ctx.org_id)
            .order_by(Invitation.created_at.desc())
            .limit(200)
        )
    ).all()
    return [
        InvitationOut(
            id=i.id,
            email=i.email,
            role=i.role,
            invited_by_name=n,
            created_at=i.created_at,
            expires_at=i.expires_at,
            accepted_at=i.accepted_at,
            revoked_at=i.revoked_at,
            status=invitation_status(i),
        )
        for i, n in rows
    ]


async def create_invitation(ctx: TenantContext, email: str, role: Role) -> tuple[Invitation, str]:
    email = email.strip().lower()
    if role == Role.OWNER and ctx.role != Role.OWNER:
        raise Forbidden("Only an Owner can invite another Owner")
    existing_member = (
        await ctx.db.execute(
            select(Membership.id)
            .join(User, User.id == Membership.user_id)
            .where(Membership.org_id == ctx.org_id, User.email == email)
        )
    ).first()
    if existing_member:
        raise Conflict("This person is already a member", code="already_member")
    quota = await ctx.db.get(OrgQuota, ctx.org_id)
    members = int(
        (
            await ctx.db.execute(
                select(func.count()).select_from(Membership).where(Membership.org_id == ctx.org_id)
            )
        ).scalar_one()
    )
    if quota and members >= quota.max_members:
        raise QuotaExceeded(f"Member limit reached ({quota.max_members})")
    pending = (
        (
            await ctx.db.execute(
                select(Invitation).where(
                    Invitation.org_id == ctx.org_id,
                    Invitation.email == email,
                    Invitation.accepted_at.is_(None),
                    Invitation.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for p in pending:
        p.revoked_at = now()
    raw = generate_token()
    inv = Invitation(
        org_id=ctx.org_id,
        email=email,
        role=role.value,
        token_hash=hash_token(raw),
        invited_by=ctx.user_id,
        expires_at=now() + INVITE_TTL,
    )
    ctx.db.add(inv)
    await ctx.db.flush()
    url = f"{get_settings().frontend_url}/accept-invite?token={raw}"
    enqueue_email(
        email,
        f"You're invited to {ctx.org.name} on SENTINEL",
        f"{ctx.principal.label} invited you to join {ctx.org.name} as {ROLE_LABELS[role]}.\n\n"
        f"Accept the invitation: {url}\n\nThe invitation expires in 7 days.",
    )
    await audit.record(
        ctx.db,
        "invitation.created",
        ctx=ctx,
        resource_type="invitation",
        resource_id=inv.id,
        summary=f"Invited {email} as {role.value}",
    )
    return inv, url


async def revoke_invitation(ctx: TenantContext, invitation_id: uuid.UUID) -> None:
    inv = await ctx.db.get(Invitation, invitation_id)
    if inv is None or inv.org_id != ctx.org_id:
        raise NotFound("Invitation not found")
    if inv.accepted_at is None and inv.revoked_at is None:
        inv.revoked_at = now()
        await audit.record(
            ctx.db,
            "invitation.revoked",
            ctx=ctx,
            resource_type="invitation",
            resource_id=inv.id,
            summary=f"Invitation for {inv.email} revoked",
        )


async def _invitation_by_token(db: AsyncSession, raw: str) -> tuple[Invitation, Organization]:
    inv = (
        await db.execute(select(Invitation).where(Invitation.token_hash == hash_token(raw)))
    ).scalar_one_or_none()
    if inv is None:
        raise NotFound("Invitation not found")
    org = await db.get(Organization, inv.org_id)
    if org is None or org.status != "active":
        raise NotFound("Invitation not found")
    return inv, org


async def preview_invitation(db: AsyncSession, raw: str) -> dict[str, Any]:
    inv, org = await _invitation_by_token(db, raw)
    return {
        "org_name": org.name,
        "org_slug": org.slug,
        "email": inv.email,
        "role": inv.role,
        "expires_at": inv.expires_at,
        "status": invitation_status(inv),
    }


async def accept_invitation(db: AsyncSession, principal: Principal, raw: str) -> Organization:
    inv, org = await _invitation_by_token(db, raw)
    if invitation_status(inv) != "pending":
        raise Conflict(f"Invitation is {invitation_status(inv)}", code="invitation_not_pending")
    if principal.user.email.lower() != inv.email.lower():
        raise Forbidden(
            "This invitation was sent to a different email address", code="invitation_email_mismatch"
        )
    exists = (
        await db.execute(
            select(Membership).where(Membership.org_id == org.id, Membership.user_id == principal.user_id)
        )
    ).scalar_one_or_none()
    if exists is None:
        db.add(Membership(org_id=org.id, user_id=principal.user_id, role=inv.role))
    inv.accepted_at, inv.accepted_by = now(), principal.user_id
    if principal.user.email_verified_at is None:
        principal.user.email_verified_at = now()  # the invite link proves mailbox ownership
    await bind_tenant_now(db, org.id)
    await audit.record(
        db,
        "invitation.accepted",
        principal=principal,
        org_id=org.id,
        resource_type="invitation",
        resource_id=inv.id,
        summary=f"{principal.user.email} joined as {inv.role}",
    )
    return org


# --- teams -------------------------------------------------------------------------------------------
async def list_teams(ctx: TenantContext) -> list[TeamOut]:
    from app.modules.services.models import Service

    teams = (
        (await ctx.db.execute(select(Team).where(Team.org_id == ctx.org_id).order_by(Team.name)))
        .scalars()
        .all()
    )
    members = (
        await ctx.db.execute(
            select(TeamMember.team_id, User)
            .join(User, User.id == TeamMember.user_id)
            .where(TeamMember.org_id == ctx.org_id)
        )
    ).all()
    counts = rows_to_dict(
        (
            await ctx.db.execute(
                select(Service.team_id, func.count())
                .where(Service.org_id == ctx.org_id, Service.team_id.is_not(None))
                .group_by(Service.team_id)
            )
        ).all()
    )
    by_team: dict[uuid.UUID, list[TeamMemberOut]] = {}
    for tid, u in members:
        by_team.setdefault(tid, []).append(TeamMemberOut(user_id=u.id, email=u.email, full_name=u.full_name))
    return [
        TeamOut(
            id=t.id,
            name=t.name,
            slug=t.slug,
            description=t.description,
            created_at=t.created_at,
            members=by_team.get(t.id, []),
            service_count=int(counts.get(t.id, 0)),
        )
        for t in teams
    ]


async def get_team(ctx: TenantContext, team_id: uuid.UUID) -> Team:
    team = await ctx.db.get(Team, team_id)
    if team is None or team.org_id != ctx.org_id:
        raise NotFound("Team not found")
    return team


async def create_team(ctx: TenantContext, name: str, description: str) -> Team:
    slug = slugify(name)
    if (await ctx.db.execute(select(Team.id).where(Team.org_id == ctx.org_id, Team.slug == slug))).first():
        raise Conflict("A team with this name already exists")
    team = Team(org_id=ctx.org_id, name=name.strip(), slug=slug, description=description)
    ctx.db.add(team)
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        "team.created",
        ctx=ctx,
        resource_type="team",
        resource_id=team.id,
        summary=f"Team {team.name} created",
    )
    return team


async def update_team(
    ctx: TenantContext, team_id: uuid.UUID, name: str | None, description: str | None
) -> Team:
    team = await get_team(ctx, team_id)
    if name:
        team.name = name.strip()
    if description is not None:
        team.description = description
    await audit.record(
        ctx.db,
        "team.updated",
        ctx=ctx,
        resource_type="team",
        resource_id=team.id,
        summary=f"Team {team.name} updated",
    )
    return team


async def delete_team(ctx: TenantContext, team_id: uuid.UUID) -> None:
    team = await get_team(ctx, team_id)
    await ctx.db.delete(team)
    await audit.record(
        ctx.db,
        "team.deleted",
        ctx=ctx,
        resource_type="team",
        resource_id=team_id,
        summary=f"Team {team.name} deleted",
    )


async def add_team_member(ctx: TenantContext, team_id: uuid.UUID, user_id: uuid.UUID) -> None:
    team = await get_team(ctx, team_id)
    member = (
        await ctx.db.execute(
            select(Membership.id).where(Membership.org_id == ctx.org_id, Membership.user_id == user_id)
        )
    ).first()
    if member is None:
        raise ValidationFailed("User is not a member of this organization")
    exists = (
        await ctx.db.execute(
            select(TeamMember.id).where(TeamMember.team_id == team.id, TeamMember.user_id == user_id)
        )
    ).first()
    if exists is None:
        ctx.db.add(TeamMember(org_id=ctx.org_id, team_id=team.id, user_id=user_id, created_at=now()))
        await audit.record(
            ctx.db,
            "team.member_added",
            ctx=ctx,
            resource_type="team",
            resource_id=team.id,
            summary=f"Member added to {team.name}",
            metadata={"user_id": str(user_id)},
        )


async def remove_team_member(ctx: TenantContext, team_id: uuid.UUID, user_id: uuid.UUID) -> None:
    team = await get_team(ctx, team_id)
    await ctx.db.execute(
        delete(TeamMember).where(TeamMember.team_id == team.id, TeamMember.user_id == user_id)
    )
    await audit.record(
        ctx.db,
        "team.member_removed",
        ctx=ctx,
        resource_type="team",
        resource_id=team.id,
        summary=f"Member removed from {team.name}",
        metadata={"user_id": str(user_id)},
    )


async def user_team_ids(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None) -> set[uuid.UUID]:
    if user_id is None:
        return set()
    rows = await db.execute(
        select(TeamMember.team_id).where(TeamMember.org_id == org_id, TeamMember.user_id == user_id)
    )
    return {r[0] for r in rows}


async def ensure_member(db: AsyncSession, org_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """Validate that a referenced user (owner, commander, assignee) belongs to the org."""
    if user_id is None:
        return
    ok = (
        await db.execute(
            select(Membership.id).where(Membership.org_id == org_id, Membership.user_id == user_id)
        )
    ).first()
    if ok is None:
        raise ValidationFailed(
            "Referenced user is not a member of this organization", details={"user_id": str(user_id)}
        )


async def ensure_team(db: AsyncSession, org_id: uuid.UUID, team_id: uuid.UUID | None) -> None:
    if team_id is None:
        return
    team = await db.get(Team, team_id)
    if team is None or team.org_id != org_id:
        raise ValidationFailed("Referenced team does not exist", details={"team_id": str(team_id)})


async def user_labels(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = await db.execute(select(User.id, User.full_name, User.email).where(User.id.in_(ids)))
    return {r.id: (r.full_name or r.email) for r in rows}
