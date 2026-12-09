from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query

from app.core.deps import TenantContext, require
from app.core.pagination import Page, PageParams, page_params
from app.core.rbac import P
from app.modules.incidents import service
from app.modules.incidents.schemas import (
    EscalateIn,
    EventOut,
    EvidenceIn,
    EvidenceOut,
    EvidenceUpdate,
    HandoverIn,
    IncidentCreate,
    IncidentDetail,
    IncidentOut,
    IncidentServiceIn,
    IncidentUpdate,
    NoteIn,
    NoteOut,
    NoteUpdate,
    PersonChange,
    RelatedIncident,
    RelatedLinkIn,
    SeverityChange,
    StatusChange,
)

router = APIRouter(prefix="/orgs/{org_id}/incidents", tags=["incidents"])


@router.get("", response_model=Page[IncidentOut])
async def list_incidents(
    status: list[str] | None = Query(None),
    severity: list[str] | None = Query(None),
    service_id: uuid.UUID | None = None,
    q: str | None = Query(None, max_length=100),
    open_only: bool = False,
    since: datetime | None = None,
    params: PageParams = Depends(page_params),
    ctx: TenantContext = require(P.INCIDENTS_READ),
) -> Page[IncidentOut]:
    items, total = await service.list_incidents(
        ctx,
        params,
        status=status,
        severity=severity,
        service_id=service_id,
        q=q,
        open_only=open_only,
        since=since,
    )
    return Page(items=items, total=total, limit=params.limit, offset=params.offset)


@router.post("", response_model=IncidentDetail, status_code=201)
async def create_incident(
    body: IncidentCreate, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> IncidentDetail:
    inc = await service.create_incident(ctx, body)
    await ctx.db.commit()
    return await service.detail(ctx, inc.id)


@router.get("/{incident_id}", response_model=IncidentDetail)
async def get_incident(
    incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)
) -> IncidentDetail:
    return await service.detail(ctx, incident_id)


@router.patch("/{incident_id}", response_model=IncidentDetail)
async def update_incident(
    incident_id: uuid.UUID, body: IncidentUpdate, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> IncidentDetail:
    await service.update_incident(ctx, incident_id, body)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.post("/{incident_id}/status", response_model=IncidentDetail)
async def change_status(
    incident_id: uuid.UUID, body: StatusChange, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> IncidentDetail:
    await service.change_status(ctx, incident_id, body)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.post("/{incident_id}/severity", response_model=IncidentDetail)
async def change_severity(
    incident_id: uuid.UUID, body: SeverityChange, ctx: TenantContext = require(P.INCIDENTS_COMMAND)
) -> IncidentDetail:
    await service.change_severity(ctx, incident_id, body.severity, body.reason)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.post("/{incident_id}/commander", response_model=IncidentDetail)
async def set_commander(
    incident_id: uuid.UUID, body: PersonChange, ctx: TenantContext = require(P.INCIDENTS_COMMAND)
) -> IncidentDetail:
    await service.set_person(ctx, incident_id, "commander_id", body.user_id)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.post("/{incident_id}/assign", response_model=IncidentDetail)
async def assign(
    incident_id: uuid.UUID, body: PersonChange, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> IncidentDetail:
    await service.set_person(ctx, incident_id, "owner_id", body.user_id)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.post("/{incident_id}/handover", response_model=IncidentDetail)
async def handover(
    incident_id: uuid.UUID, body: HandoverIn, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> IncidentDetail:
    await service.handover(ctx, incident_id, body)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.post("/{incident_id}/escalate", response_model=IncidentDetail)
async def escalate(
    incident_id: uuid.UUID, body: EscalateIn, ctx: TenantContext = require(P.INCIDENTS_COMMAND)
) -> IncidentDetail:
    inc = await service.get_incident(ctx.db, ctx.org_id, incident_id)
    await service.escalate(ctx.db, ctx.org_id, inc, body.reason, ctx.principal)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.get("/{incident_id}/timeline", response_model=list[EventOut])
async def timeline(incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)) -> list[EventOut]:
    return await service.timeline(ctx, incident_id)


@router.get("/{incident_id}/notes", response_model=list[NoteOut])
async def list_notes(incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)) -> list[NoteOut]:
    return await service.list_notes(ctx, incident_id)


@router.post("/{incident_id}/notes", response_model=NoteOut, status_code=201)
async def add_note(
    incident_id: uuid.UUID, body: NoteIn, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> NoteOut:
    note = await service.add_note(ctx, incident_id, body)
    await ctx.db.commit()
    return next(n for n in await service.list_notes(ctx, incident_id) if n.id == note.id)


@router.patch("/{incident_id}/notes/{note_id}", response_model=NoteOut)
async def update_note(
    incident_id: uuid.UUID,
    note_id: uuid.UUID,
    body: NoteUpdate,
    ctx: TenantContext = require(P.INCIDENTS_WRITE),
) -> NoteOut:
    await service.update_note(ctx, incident_id, note_id, body)
    await ctx.db.commit()
    return next(n for n in await service.list_notes(ctx, incident_id) if n.id == note_id)


@router.delete("/{incident_id}/notes/{note_id}", status_code=204, response_model=None)
async def delete_note(
    incident_id: uuid.UUID, note_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> None:
    await service.delete_note(ctx, incident_id, note_id)
    await ctx.db.commit()


@router.get("/{incident_id}/evidence", response_model=list[EvidenceOut])
async def list_evidence(
    incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)
) -> list[EvidenceOut]:
    return await service.list_evidence(ctx, incident_id)


@router.post("/{incident_id}/evidence", response_model=EvidenceOut, status_code=201)
async def add_evidence(
    incident_id: uuid.UUID, body: EvidenceIn, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> EvidenceOut:
    ev = await service.add_evidence(ctx, incident_id, body)
    await ctx.db.commit()
    return (await service.evidence_out(ctx.db, [ev]))[0]


@router.patch("/{incident_id}/evidence/{evidence_id}", response_model=EvidenceOut)
async def update_evidence(
    incident_id: uuid.UUID,
    evidence_id: uuid.UUID,
    body: EvidenceUpdate,
    ctx: TenantContext = require(P.INCIDENTS_WRITE),
) -> EvidenceOut:
    ev = await service.update_evidence(ctx, incident_id, evidence_id, body)
    await ctx.db.commit()
    return (await service.evidence_out(ctx.db, [ev]))[0]


@router.post("/{incident_id}/services", response_model=IncidentDetail)
async def add_service(
    incident_id: uuid.UUID, body: IncidentServiceIn, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> IncidentDetail:
    await service.add_service(ctx, incident_id, body.service_id, body.role)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.delete("/{incident_id}/services/{service_id}", response_model=IncidentDetail)
async def remove_service(
    incident_id: uuid.UUID, service_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> IncidentDetail:
    await service.remove_service(ctx, incident_id, service_id)
    await ctx.db.commit()
    return await service.detail(ctx, incident_id)


@router.get("/{incident_id}/related", response_model=list[RelatedIncident])
async def related(
    incident_id: uuid.UUID, ctx: TenantContext = require(P.INCIDENTS_READ)
) -> list[RelatedIncident]:
    return await service.related(ctx, incident_id)


@router.post("/{incident_id}/related", response_model=list[RelatedIncident])
async def link_related(
    incident_id: uuid.UUID, body: RelatedLinkIn, ctx: TenantContext = require(P.INCIDENTS_WRITE)
) -> list[RelatedIncident]:
    await service.link_related(ctx, incident_id, body.related_incident_id, body.reason)
    await ctx.db.commit()
    return await service.related(ctx, incident_id)
