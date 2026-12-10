from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.deps import DB, CurrentPrincipal, Tenant, TenantContext, require
from app.core.rbac import P
from app.modules.orgs import service
from app.modules.orgs.schemas import (
    InvitationCreate,
    InvitationCreated,
    InvitationOut,
    InvitationPreview,
    MemberOut,
    MemberUpdate,
    OrgCreate,
    OrgOut,
    OrgUpdate,
    PoliciesOut,
    TeamCreate,
    TeamMemberAdd,
    TeamOut,
    TeamUpdate,
)

router = APIRouter(prefix="/orgs", tags=["organizations"])
invites_router = APIRouter(prefix="/auth/invitations", tags=["auth"])


class DeletionIn(BaseModel):
    confirm_slug: str = Field(min_length=1, max_length=64)


class AcceptIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@router.get("", response_model=list[OrgOut])
async def list_orgs(principal: CurrentPrincipal, db: DB) -> list[OrgOut]:
    return await service.list_user_orgs(db, principal.user.id)


@router.post("", response_model=OrgOut, status_code=201)
async def create_org(body: OrgCreate, principal: CurrentPrincipal, db: DB) -> OrgOut:
    org = await service.create_org(db, principal, body.name, body.slug)
    await db.commit()
    return service.org_out(org, "owner")


@router.get("/{org_id}", response_model=OrgOut)
async def get_org(ctx: Tenant) -> OrgOut:
    return service.org_out(ctx.org, ctx.role.value)


@router.patch("/{org_id}", response_model=OrgOut)
async def update_org(body: OrgUpdate, ctx: TenantContext = require(P.ORG_UPDATE)) -> OrgOut:
    org = await service.update_org(ctx, body.name, body.timezone)
    await ctx.db.commit()
    return service.org_out(org, ctx.role.value)


@router.post("/{org_id}/deletion", response_model=OrgOut)
async def request_deletion(body: DeletionIn, ctx: TenantContext = require(P.ORG_DELETE)) -> OrgOut:
    org = await service.request_deletion(ctx, body.confirm_slug)
    await ctx.db.commit()
    return service.org_out(org, ctx.role.value)


@router.delete("/{org_id}/deletion", response_model=OrgOut)
async def cancel_deletion(ctx: TenantContext = require(P.ORG_DELETE)) -> OrgOut:
    org = await service.cancel_deletion(ctx)
    await ctx.db.commit()
    return service.org_out(org, ctx.role.value)


@router.get("/{org_id}/policies", response_model=PoliciesOut)
async def get_policies(ctx: TenantContext = require(P.ORG_READ)) -> PoliciesOut:
    return await service.get_policies(ctx)


@router.put("/{org_id}/policies", response_model=PoliciesOut)
async def put_policies(body: PoliciesOut, ctx: TenantContext = require(P.ORG_UPDATE)) -> PoliciesOut:
    out = await service.update_policies(ctx, body)
    await ctx.db.commit()
    return out


@router.get("/{org_id}/members", response_model=list[MemberOut])
async def list_members(ctx: TenantContext = require(P.MEMBERS_READ)) -> list[MemberOut]:
    return await service.list_members(ctx)


@router.patch("/{org_id}/members/{membership_id}", response_model=list[MemberOut])
async def update_member(
    membership_id: uuid.UUID, body: MemberUpdate, ctx: TenantContext = require(P.MEMBERS_MANAGE)
) -> list[MemberOut]:
    await service.change_role(ctx, membership_id, body.role)
    await ctx.db.commit()
    return await service.list_members(ctx)


@router.delete("/{org_id}/members/{membership_id}", status_code=204, response_model=None)
async def remove_member(membership_id: uuid.UUID, ctx: TenantContext = require(P.MEMBERS_MANAGE)) -> None:
    await service.remove_member(ctx, membership_id)
    await ctx.db.commit()


@router.get("/{org_id}/invitations", response_model=list[InvitationOut])
async def list_invitations(ctx: TenantContext = require(P.MEMBERS_MANAGE)) -> list[InvitationOut]:
    return await service.list_invitations(ctx)


@router.post("/{org_id}/invitations", response_model=InvitationCreated, status_code=201)
async def create_invitation(
    body: InvitationCreate, ctx: TenantContext = require(P.MEMBERS_MANAGE)
) -> InvitationCreated:
    inv, url = await service.create_invitation(ctx, body.email, body.role)
    await ctx.db.commit()
    return InvitationCreated(
        id=inv.id,
        email=inv.email,
        role=inv.role,
        invited_by_name=ctx.principal.label,
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        accepted_at=None,
        revoked_at=None,
        status="pending",
        accept_url=url,
    )


@router.delete("/{org_id}/invitations/{invitation_id}", status_code=204, response_model=None)
async def revoke_invitation(invitation_id: uuid.UUID, ctx: TenantContext = require(P.MEMBERS_MANAGE)) -> None:
    await service.revoke_invitation(ctx, invitation_id)
    await ctx.db.commit()


@router.get("/{org_id}/teams", response_model=list[TeamOut])
async def list_teams(ctx: TenantContext = require(P.MEMBERS_READ)) -> list[TeamOut]:
    return await service.list_teams(ctx)


@router.post("/{org_id}/teams", response_model=list[TeamOut], status_code=201)
async def create_team(body: TeamCreate, ctx: TenantContext = require(P.TEAMS_MANAGE)) -> list[TeamOut]:
    await service.create_team(ctx, body.name, body.description)
    await ctx.db.commit()
    return await service.list_teams(ctx)


@router.patch("/{org_id}/teams/{team_id}", response_model=list[TeamOut])
async def update_team(
    team_id: uuid.UUID, body: TeamUpdate, ctx: TenantContext = require(P.TEAMS_MANAGE)
) -> list[TeamOut]:
    await service.update_team(ctx, team_id, body.name, body.description)
    await ctx.db.commit()
    return await service.list_teams(ctx)


@router.delete("/{org_id}/teams/{team_id}", status_code=204, response_model=None)
async def delete_team(team_id: uuid.UUID, ctx: TenantContext = require(P.TEAMS_MANAGE)) -> None:
    await service.delete_team(ctx, team_id)
    await ctx.db.commit()


@router.post("/{org_id}/teams/{team_id}/members", response_model=list[TeamOut])
async def add_team_member(
    team_id: uuid.UUID, body: TeamMemberAdd, ctx: TenantContext = require(P.TEAMS_MANAGE)
) -> list[TeamOut]:
    await service.add_team_member(ctx, team_id, body.user_id)
    await ctx.db.commit()
    return await service.list_teams(ctx)


@router.delete("/{org_id}/teams/{team_id}/members/{user_id}", response_model=list[TeamOut])
async def remove_team_member(
    team_id: uuid.UUID, user_id: uuid.UUID, ctx: TenantContext = require(P.TEAMS_MANAGE)
) -> list[TeamOut]:
    await service.remove_team_member(ctx, team_id, user_id)
    await ctx.db.commit()
    return await service.list_teams(ctx)


@invites_router.get("/{token}", response_model=InvitationPreview)
async def preview_invitation(token: str, db: DB) -> InvitationPreview:
    return InvitationPreview(**await service.preview_invitation(db, token))


@invites_router.post("/accept", response_model=OrgOut)
async def accept_invitation(body: AcceptIn, principal: CurrentPrincipal, db: DB) -> OrgOut:
    org = await service.accept_invitation(db, principal, body.token)
    await db.commit()
    from sqlalchemy import select

    from app.modules.orgs.models import Membership

    role = (
        await db.execute(
            select(Membership.role).where(
                Membership.org_id == org.id, Membership.user_id == principal.user_id
            )
        )
    ).scalar_one()
    return service.org_out(org, role)
