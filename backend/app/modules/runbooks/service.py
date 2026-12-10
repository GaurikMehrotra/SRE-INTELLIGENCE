"""Versioned runbooks with full-text search, service links, team-restricted visibility and incident
recommendations (deterministic, citing the evidence that made each runbook relevant)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, delete, func, or_, select

from app.core.deps import TenantContext
from app.core.errors import Conflict, Forbidden, NotFound
from app.core.rbac import Role
from app.modules.audit import service as audit
from app.modules.correlation.service import latest_succeeded
from app.modules.incidents import service as incidents
from app.modules.orgs import service as orgs
from app.modules.runbooks.models import IncidentRunbook, Runbook, RunbookService, RunbookVersion
from app.modules.services.models import Service


class RunbookIn(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    summary: str = Field("", max_length=2000)
    content: str = Field(min_length=1, max_length=200_000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    service_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    visibility_team_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class RunbookUpdate(BaseModel):
    title: str | None = Field(None, min_length=3, max_length=300)
    summary: str | None = Field(None, max_length=2000)
    content: str | None = Field(None, min_length=1, max_length=200_000)
    tags: list[str] | None = Field(None, max_length=20)
    service_ids: list[uuid.UUID] | None = Field(None, max_length=50)
    visibility_team_ids: list[uuid.UUID] | None = Field(None, max_length=20)
    change_note: str = Field("", max_length=1000)
    archived: bool | None = None


class RunbookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    slug: str
    summary: str
    content: str
    current_version: int
    tags: list[str]
    visibility_team_ids: list[uuid.UUID]
    archived: bool
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    services: list[dict[str, Any]] = Field(default_factory=list)
    rank: float | None = None


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    version: int
    title: str
    summary: str
    content: str
    change_note: str
    author_id: uuid.UUID | None
    author_label: str = ""
    created_at: datetime


class Recommendation(BaseModel):
    runbook: RunbookOut
    score: float
    reasons: list[str]
    evidence_refs: list[str]
    linked: bool


class LinkIn(BaseModel):
    runbook_id: uuid.UUID
    reason: str = Field("", max_length=2000)


def now() -> datetime:
    return datetime.now(UTC)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:100] or "runbook"


async def _visible_filter(ctx: TenantContext) -> Any:
    if ctx.role in (Role.OWNER, Role.ADMIN):
        return None
    teams = list(await orgs.user_team_ids(ctx.db, ctx.org_id, ctx.user_id))
    cond = func.cardinality(Runbook.visibility_team_ids) == 0
    if teams:
        cond = or_(cond, Runbook.visibility_team_ids.overlap(teams))
    return cond


async def _check_visible(ctx: TenantContext, rb: Runbook) -> None:
    if not rb.visibility_team_ids or ctx.role in (Role.OWNER, Role.ADMIN):
        return
    teams = await orgs.user_team_ids(ctx.db, ctx.org_id, ctx.user_id)
    if not teams & set(rb.visibility_team_ids):
        raise NotFound("Runbook not found")  # do not reveal restricted runbooks


async def get_runbook(ctx: TenantContext, rb_id: uuid.UUID) -> Runbook:
    rb = await ctx.db.get(Runbook, rb_id)
    if rb is None or rb.org_id != ctx.org_id:
        raise NotFound("Runbook not found")
    await _check_visible(ctx, rb)
    return rb


async def to_out(
    ctx: TenantContext, items: list[Runbook], ranks: dict[uuid.UUID, float] | None = None
) -> list[RunbookOut]:
    ids = [r.id for r in items]
    svc: dict[uuid.UUID, list[dict[str, Any]]] = {i: [] for i in ids}
    if ids:
        for rid, sid, name in (
            await ctx.db.execute(
                select(RunbookService.runbook_id, Service.id, Service.name)
                .join(Service, Service.id == RunbookService.service_id)
                .where(RunbookService.runbook_id.in_(ids))
            )
        ).all():
            svc[rid].append({"id": str(sid), "name": name})
    out = []
    for r in items:
        o = RunbookOut.model_validate(r)
        o.services = sorted(svc.get(r.id, []), key=lambda s: s["name"])
        o.rank = (ranks or {}).get(r.id)
        out.append(o)
    return out


async def list_runbooks(
    ctx: TenantContext, *, q: str | None, service_id: uuid.UUID | None, include_archived: bool
) -> list[RunbookOut]:
    stmt: Select[Any] = select(Runbook).where(Runbook.org_id == ctx.org_id)
    vis = await _visible_filter(ctx)
    if vis is not None:
        stmt = stmt.where(vis)
    if not include_archived:
        stmt = stmt.where(Runbook.archived.is_(False))
    if service_id:
        stmt = stmt.where(
            Runbook.id.in_(select(RunbookService.runbook_id).where(RunbookService.service_id == service_id))
        )
    ranks: dict[uuid.UUID, float] = {}
    if q and q.strip():
        tsq = func.websearch_to_tsquery("english", q.strip()[:200])
        rank = func.ts_rank(Runbook.search_vector, tsq)
        rows = (
            await ctx.db.execute(
                stmt.add_columns(rank)
                .where(Runbook.search_vector.op("@@")(tsq))
                .order_by(rank.desc())
                .limit(100)
            )
        ).all()
        ranks = {r.id: round(float(k), 4) for r, k in rows}
        return await to_out(ctx, [r for r, _ in rows], ranks)
    items = list((await ctx.db.execute(stmt.order_by(Runbook.title).limit(500))).scalars())
    return await to_out(ctx, items)


async def _set_services(ctx: TenantContext, rb: Runbook, service_ids: list[uuid.UUID]) -> None:
    valid = set(
        (
            await ctx.db.execute(
                select(Service.id).where(Service.org_id == ctx.org_id, Service.id.in_(service_ids))
            )
        ).scalars()
    )
    await ctx.db.execute(delete(RunbookService).where(RunbookService.runbook_id == rb.id))
    for sid in dict.fromkeys(service_ids):
        if sid in valid:
            ctx.db.add(RunbookService(org_id=ctx.org_id, runbook_id=rb.id, service_id=sid))


async def create(ctx: TenantContext, body: RunbookIn) -> Runbook:
    for t in body.visibility_team_ids:
        await orgs.ensure_team(ctx.db, ctx.org_id, t)
    base, n, slug = slugify(body.title), 1, slugify(body.title)
    while (
        await ctx.db.execute(select(Runbook.id).where(Runbook.org_id == ctx.org_id, Runbook.slug == slug))
    ).first():
        n += 1
        slug = f"{base}-{n}"
    rb = Runbook(
        org_id=ctx.org_id,
        title=body.title,
        slug=slug,
        summary=body.summary,
        content=body.content,
        tags=body.tags,
        visibility_team_ids=body.visibility_team_ids,
        current_version=1,
        created_by=ctx.user_id,
        updated_by=ctx.user_id,
    )
    ctx.db.add(rb)
    await ctx.db.flush()
    ctx.db.add(
        RunbookVersion(
            org_id=ctx.org_id,
            runbook_id=rb.id,
            version=1,
            title=rb.title,
            summary=rb.summary,
            content=rb.content,
            change_note="Created",
            author_id=ctx.user_id,
            created_at=now(),
        )
    )
    await _set_services(ctx, rb, body.service_ids)
    await audit.record(
        ctx.db, "runbook.created", ctx=ctx, resource_type="runbook", resource_id=rb.id, summary=rb.title
    )
    return rb


async def update(ctx: TenantContext, rb_id: uuid.UUID, body: RunbookUpdate) -> Runbook:
    rb = await get_runbook(ctx, rb_id)
    changes = body.model_dump(exclude_unset=True)
    for t in changes.get("visibility_team_ids") or []:
        await orgs.ensure_team(ctx.db, ctx.org_id, t)
    content_changed = any(
        k in changes and changes[k] is not None and changes[k] != getattr(rb, k)
        for k in ("title", "summary", "content")
    )
    for k in ("title", "summary", "content", "tags", "visibility_team_ids", "archived"):
        if k in changes and changes[k] is not None:
            setattr(rb, k, changes[k])
    if "service_ids" in changes and changes["service_ids"] is not None:
        await _set_services(ctx, rb, changes["service_ids"])
    if content_changed:
        rb.current_version += 1
        ctx.db.add(
            RunbookVersion(
                org_id=ctx.org_id,
                runbook_id=rb.id,
                version=rb.current_version,
                title=rb.title,
                summary=rb.summary,
                content=rb.content,
                change_note=body.change_note,
                author_id=ctx.user_id,
                created_at=now(),
            )
        )
    rb.updated_by = ctx.user_id
    await audit.record(
        ctx.db,
        "runbook.updated",
        ctx=ctx,
        resource_type="runbook",
        resource_id=rb.id,
        summary=f"v{rb.current_version}: {', '.join(changes)}",
    )
    return rb


async def archive(ctx: TenantContext, rb_id: uuid.UUID) -> None:
    rb = await get_runbook(ctx, rb_id)
    if rb.archived:
        raise Conflict("Runbook is already archived")
    rb.archived = True
    await audit.record(
        ctx.db, "runbook.archived", ctx=ctx, resource_type="runbook", resource_id=rb.id, summary=rb.title
    )


async def versions(ctx: TenantContext, rb_id: uuid.UUID) -> list[VersionOut]:
    rb = await get_runbook(ctx, rb_id)
    rows = list(
        (
            await ctx.db.execute(
                select(RunbookVersion)
                .where(RunbookVersion.runbook_id == rb.id)
                .order_by(RunbookVersion.version.desc())
            )
        ).scalars()
    )
    labels = await orgs.user_labels(ctx.db, {v.author_id for v in rows if v.author_id})
    return [
        VersionOut.model_validate(v).model_copy(
            update={"author_label": labels.get(v.author_id, "") if v.author_id else ""}
        )
        for v in rows
    ]


# --- incident recommendations -------------------------------------------------------------------------------------
KIND_TERMS = {
    "deployment": "rollback deployment release",
    "resource": "cpu memory saturation connection pool",
    "external": "partner outage external dependency",
    "dependency": "dependency failure",
    "latency": "latency slow",
    "errors": "error rate",
}


async def recommend(ctx: TenantContext, incident_id: uuid.UUID) -> list[Recommendation]:
    inc = await incidents.get_incident(ctx.db, ctx.org_id, incident_id)
    linked = set(
        (
            await ctx.db.execute(
                select(IncidentRunbook.runbook_id).where(IncidentRunbook.incident_id == inc.id)
            )
        ).scalars()
    )
    svc_rows = await incidents.incident_service_names(ctx.db, inc.id)
    svc_ids = {s.id: s.name for s, _ in svc_rows}
    run = await latest_succeeded(ctx.db, inc.id)
    cand_refs: dict[str, list[str]] = {}
    terms = [inc.title]
    if run:
        for c in run.candidate_causes[:3]:
            cand_refs[c["service"]] = c.get("supporting_refs", [])[:3]
            terms.append(KIND_TERMS.get(c.get("kind", ""), ""))
    vis = await _visible_filter(ctx)
    scores: dict[uuid.UUID, tuple[float, list[str], list[str]]] = {}
    if svc_ids:
        stmt = (
            select(RunbookService.runbook_id, RunbookService.service_id)
            .join(Runbook, Runbook.id == RunbookService.runbook_id)
            .where(RunbookService.service_id.in_(list(svc_ids)), Runbook.archived.is_(False))
        )
        if vis is not None:
            stmt = stmt.where(vis)
        for rid, sid in (await ctx.db.execute(stmt)).all():
            name = svc_ids[sid]
            s, reasons, refs = scores.get(rid, (0.0, [], []))
            bonus = 0.5 if name in cand_refs else 0.3
            reasons.append(f"covers {name}" + (" (a candidate cause)" if name in cand_refs else ""))
            scores[rid] = (s + bonus, reasons, refs + cand_refs.get(name, []))
    words = " ".join(t for t in terms if t)
    query = " OR ".join(sorted({w for w in re.findall(r"[a-z]{4,}", words.lower())}))[:500]
    if query:
        tsq = func.websearch_to_tsquery("english", query)
        rank = func.ts_rank(Runbook.search_vector, tsq)
        stmt = (
            select(Runbook.id, rank)
            .where(
                Runbook.org_id == ctx.org_id, Runbook.archived.is_(False), Runbook.search_vector.op("@@")(tsq)
            )
            .order_by(rank.desc())
            .limit(10)
        )
        if vis is not None:
            stmt = stmt.where(vis)
        for rid, r in (await ctx.db.execute(stmt)).all():
            s, reasons, refs = scores.get(rid, (0.0, [], []))
            scores[rid] = (
                s + min(0.4, float(r) * 4),
                [*reasons, "text matches the incident and candidate causes"],
                refs,
            )
    for rid in linked:
        s, reasons, refs = scores.get(rid, (0.0, [], []))
        scores[rid] = (max(s, 1.0), ["linked to this incident", *reasons], refs)
    if not scores:
        return []
    rbs = {
        r.id: r for r in (await ctx.db.execute(select(Runbook).where(Runbook.id.in_(list(scores))))).scalars()
    }
    outs = {o.id: o for o in await to_out(ctx, list(rbs.values()))}
    recs = [
        Recommendation(
            runbook=outs[rid],
            score=round(min(s, 1.0), 3),
            reasons=list(dict.fromkeys(reasons)),
            evidence_refs=list(dict.fromkeys(refs)),
            linked=rid in linked,
        )
        for rid, (s, reasons, refs) in scores.items()
        if rid in outs
    ]
    recs.sort(key=lambda r: (-r.score, r.runbook.title))
    return recs[:10]


async def link(ctx: TenantContext, incident_id: uuid.UUID, body: LinkIn) -> None:
    inc = await incidents.get_incident(ctx.db, ctx.org_id, incident_id)
    rb = await get_runbook(ctx, body.runbook_id)
    if rb.archived:
        raise Forbidden("Archived runbooks cannot be linked")
    if (
        await ctx.db.execute(
            select(IncidentRunbook.id).where(
                IncidentRunbook.incident_id == inc.id, IncidentRunbook.runbook_id == rb.id
            )
        )
    ).first():
        raise Conflict("Runbook already linked", code="already_linked")
    ctx.db.add(
        IncidentRunbook(
            org_id=ctx.org_id,
            incident_id=inc.id,
            runbook_id=rb.id,
            linked_by=ctx.user_id,
            reason=body.reason,
            created_at=now(),
        )
    )
    await incidents.add_event(
        ctx.db,
        inc,
        "runbook_linked",
        f"Runbook linked: {rb.title}",
        principal=ctx.principal,
        data={"runbook_id": str(rb.id)},
    )
