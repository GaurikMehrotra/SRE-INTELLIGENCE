"""Postmortems: deterministic draft from the incident record (optionally enriched by AI), human editing,
review/approval (four-eyes), publication and export. Follow-up tasks with owners and due dates."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import rows_to_dict
from app.core.deps import TenantContext
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.rbac import P
from app.modules.audit import service as audit
from app.modules.correlation.service import latest_succeeded
from app.modules.incidents import service as incidents
from app.modules.incidents.models import Incident, IncidentEvent
from app.modules.orgs import flags
from app.modules.orgs import service as orgs
from app.modules.postmortems.models import FollowUpTask, Postmortem, PostmortemReview
from app.modules.postmortems.schemas import (
    FollowUpIn,
    FollowUpOut,
    FollowUpUpdate,
    PostmortemOut,
    PostmortemUpdate,
    ReviewOut,
)

TIMELINE_KINDS = {
    "created",
    "impact_started",
    "alert_linked",
    "status_changed",
    "severity_changed",
    "escalation",
    "action_executed",
    "action_approved",
    "diagnostic_run",
    "finding_added",
    "handover",
    "alert_resolved",
    "correlation_completed",
}


def now() -> datetime:
    return datetime.now(UTC)


def _dur(a: datetime | None, b: datetime | None) -> str:
    if not a or not b:
        return "unknown"
    mins = int((b - a).total_seconds() // 60)
    return f"{mins // 60} h {mins % 60} min" if mins >= 60 else f"{mins} min"


async def draft(db: AsyncSession, inc: Incident) -> dict[str, Any]:
    """Deterministic draft built only from stored facts; every hypothesis keeps its evidence references."""
    services = await incidents.incident_service_names(db, inc.id)
    names = ", ".join(sorted(s.name for s, _ in services)) or "no services recorded"
    run = await latest_succeeded(db, inc.id)
    events = list(
        (
            await db.execute(
                select(IncidentEvent)
                .where(IncidentEvent.incident_id == inc.id)
                .order_by(IncidentEvent.occurred_at)
            )
        ).scalars()
    )
    timeline = [
        {
            "at": e.occurred_at.isoformat(),
            "description": e.summary,
            "evidence_refs": [],
            "source": f"incident:{e.kind}",
        }
        for e in events
        if e.kind in TIMELINE_KINDS
    ]
    refs: set[str] = set()
    if run:
        for item in run.timeline:
            if item.get("kind") in ("metric", "deployment", "dependency"):
                timeline.append(
                    {
                        "at": item["at"],
                        "description": item["title"],
                        "evidence_refs": [item["ref"]],
                        "source": "correlation",
                    }
                )
                refs.add(item["ref"])
    timeline.sort(key=lambda x: str(x["at"]))
    hypotheses: list[dict[str, Any]] = []
    if run:
        for c in run.candidate_causes[:3]:
            conf = "medium" if c.get("score", 0) >= 0.65 and run.sufficiency.get("sufficient") else "low"
            cat = {
                "deployment": "deployment",
                "resource": "resource_saturation",
                "external": "dependency_failure",
                "dependency": "dependency_failure",
            }.get(c.get("kind", ""), "unknown")
            hypotheses.append(
                {
                    "statement": f"{c['service']} ({c['kind']}) is the most likely origin"
                    if not hypotheses
                    else f"{c['service']} ({c['kind']}) contributed",
                    "confidence": conf,
                    "supporting_evidence": c.get("supporting_refs", []),
                    "contradicting_evidence": c.get("contradicting_refs", []),
                    "reasoning": "; ".join(c.get("rationale", [])),
                    "category": cat,
                    "source": "correlation",
                }
            )
            refs |= set(c.get("supporting_refs", []))
    gaps: list[str] = []
    metrics = incidents._metrics(inc)
    if (metrics.get("time_to_detect_seconds") or 0) > 300:
        gaps.append(f"Detection took {_dur(inc.started_at, inc.detected_at)} after impact started")
    if (metrics.get("time_to_acknowledge_seconds") or 0) > 900:
        gaps.append(f"Acknowledgement took {_dur(inc.detected_at, inc.acknowledged_at)}")
    if run:
        gaps += [
            str(g.get("detail"))
            for g in run.gaps
            if g.get("kind") in ("no_metrics", "backend_unavailable", "no_error_traces")
        ][:5]
    summary = (
        f"INC-{inc.number} ({inc.severity}) affected {names}. Impact started {inc.started_at:%Y-%m-%d %H:%M} UTC, "
        f"was detected after {_dur(inc.started_at, inc.detected_at)} and resolved after "
        f"{_dur(inc.started_at, inc.resolved_at)}."
    )
    if inc.resolution_summary:
        summary += f" Resolution: {inc.resolution_summary}"
    impact = inc.impact_summary or (
        f"{'Customer-facing impact' if inc.customer_impact else 'Impact'} on {names} for "
        f"{_dur(inc.started_at, inc.mitigated_at or inc.resolved_at)}."
    )
    return {
        "title": f"Postmortem: INC-{inc.number} {inc.title}"[:300],
        "summary": summary,
        "impact": impact,
        "timeline": timeline[:300],
        "root_cause_hypotheses": hypotheses,
        "confirmed_cause": inc.root_cause_summary,
        "contributing_factors": [],
        "resolution": inc.resolution_summary,
        "lessons_learned": [],
        "detection_gaps": gaps,
        "evidence_refs": sorted(refs),
    }


async def get_pm(ctx: TenantContext, pm_id: uuid.UUID) -> Postmortem:
    pm = await ctx.db.get(Postmortem, pm_id)
    if pm is None or pm.org_id != ctx.org_id:
        raise NotFound("Postmortem not found")
    return pm


async def create(ctx: TenantContext, incident_id: uuid.UUID, use_ai: bool) -> Postmortem:
    inc = await incidents.get_incident(ctx.db, ctx.org_id, incident_id)
    if (await ctx.db.execute(select(Postmortem.id).where(Postmortem.incident_id == inc.id))).first():
        raise Conflict("This incident already has a postmortem", code="postmortem_exists")
    if inc.status not in ("resolved", "closed", "monitoring"):
        raise Conflict(
            "Postmortems are written once the incident is mitigated or resolved", code="incident_not_resolved"
        )
    pm = Postmortem(
        org_id=ctx.org_id,
        incident_id=inc.id,
        status="draft",
        author_id=ctx.user_id,
        **await draft(ctx.db, inc),
    )
    ctx.db.add(pm)
    await ctx.db.flush()
    if use_ai:
        ctx.require(P.AI_INVOKE)
        await flags.require(ctx.db, ctx.org_id, "ai_postmortem_draft")
        from app.modules.ai import service as ai

        analysis = await ai.request_analysis(ctx, inc.id, "postmortem", "")
        await ctx.db.flush()
        pm.ai_analysis_id = analysis.id
    await incidents.add_event(
        ctx.db,
        inc,
        "postmortem_created",
        "Postmortem draft created" + (" (AI enrichment requested)" if use_ai else ""),
        principal=ctx.principal,
        data={"postmortem_id": str(pm.id)},
    )
    await audit.record(
        ctx.db,
        "postmortem.created",
        ctx=ctx,
        resource_type="postmortem",
        resource_id=pm.id,
        summary=pm.title,
        metadata={"use_ai": use_ai},
    )
    return pm


async def apply_ai_draft(db: AsyncSession, analysis: Any) -> None:
    """Merge a completed AI postmortem analysis into an untouched draft. Called by the AI worker."""
    pm = (
        await db.execute(select(Postmortem).where(Postmortem.ai_analysis_id == analysis.id))
    ).scalar_one_or_none()
    if (
        pm is None
        or pm.status != "draft"
        or pm.version != 1
        or analysis.status not in ("completed", "abstained")
    ):
        return
    out = analysis.output
    if out.get("summary"):
        pm.summary = f"{out['summary']}\n\n— Deterministic facts —\n{pm.summary}"
    if out.get("impact"):
        pm.impact = out["impact"]
    hyps = [{**h, "source": "ai"} for h in out.get("root_cause_hypotheses", [])]
    pm.root_cause_hypotheses = [*pm.root_cause_hypotheses, *hyps]
    for field in ("contributing_factors", "lessons_learned", "detection_gaps"):
        merged = list(dict.fromkeys([*getattr(pm, field), *out.get(field, [])]))
        setattr(pm, field, merged[:50])
    pm.ai_generated = True
    pm.evidence_refs = sorted(set(pm.evidence_refs) | set(analysis.evidence_refs))


async def to_out(ctx: TenantContext, pm: Postmortem) -> PostmortemOut:
    o = PostmortemOut.model_validate(pm)
    inc = await ctx.db.get(Incident, pm.incident_id)
    if inc:
        o.incident_number, o.incident_severity = inc.number, inc.severity
    reviews = list(
        (
            await ctx.db.execute(
                select(PostmortemReview)
                .where(PostmortemReview.postmortem_id == pm.id)
                .order_by(PostmortemReview.created_at)
            )
        ).scalars()
    )
    labels = await orgs.user_labels(ctx.db, {r.reviewer_id for r in reviews if r.reviewer_id})
    o.reviews = [
        ReviewOut.model_validate(r).model_copy(
            update={"reviewer_label": labels.get(r.reviewer_id, "") if r.reviewer_id else ""}
        )
        for r in reviews
    ]
    o.follow_ups = await follow_up_out(
        ctx,
        list(
            (
                await ctx.db.execute(
                    select(FollowUpTask)
                    .where(FollowUpTask.postmortem_id == pm.id)
                    .order_by(FollowUpTask.created_at)
                )
            ).scalars()
        ),
    )
    return o


async def list_pms(ctx: TenantContext, status: str | None) -> list[PostmortemOut]:
    stmt = select(Postmortem).where(Postmortem.org_id == ctx.org_id)
    if status:
        stmt = stmt.where(Postmortem.status == status)
    rows = list((await ctx.db.execute(stmt.order_by(Postmortem.created_at.desc()).limit(200))).scalars())
    nums = (
        rows_to_dict(
            (
                await ctx.db.execute(
                    select(Incident.id, Incident.number).where(Incident.id.in_([p.incident_id for p in rows]))
                )
            ).all()
        )
        if rows
        else {}
    )
    out = []
    for p in rows:
        o = PostmortemOut.model_validate(p)
        o.incident_number = nums.get(p.incident_id)
        out.append(o)
    return out


async def update(ctx: TenantContext, pm_id: uuid.UUID, body: PostmortemUpdate) -> Postmortem:
    pm = await get_pm(ctx, pm_id)
    if pm.status not in ("draft", "changes_requested"):
        raise Conflict(f"A {pm.status} postmortem cannot be edited", code="postmortem_locked")
    changes = body.model_dump(exclude_unset=True, mode="json")
    for k, v in changes.items():
        if v is not None:
            setattr(pm, k, v)
    if changes:
        pm.version += 1
        if pm.status == "changes_requested":
            pm.status = "draft"
    await audit.record(
        ctx.db,
        "postmortem.updated",
        ctx=ctx,
        resource_type="postmortem",
        resource_id=pm.id,
        summary=f"v{pm.version}: {', '.join(changes)}",
    )
    return pm


async def submit(ctx: TenantContext, pm_id: uuid.UUID) -> Postmortem:
    pm = await get_pm(ctx, pm_id)
    if pm.status not in ("draft", "changes_requested"):
        raise Conflict(f"A {pm.status} postmortem cannot be submitted", code="invalid_postmortem_state")
    missing = [f for f in ("summary", "impact", "resolution") if len(getattr(pm, f).strip()) < 10]
    if not pm.confirmed_cause.strip() and not pm.root_cause_hypotheses:
        missing.append("confirmed_cause or root_cause_hypotheses")
    if missing:
        raise ValidationFailed(
            "Complete the postmortem before review",
            code="postmortem_incomplete",
            details={"missing": missing},
        )
    pm.status = "in_review"
    await audit.record(ctx.db, "postmortem.submitted", ctx=ctx, resource_type="postmortem", resource_id=pm.id)
    return pm


async def review(ctx: TenantContext, pm_id: uuid.UUID, decision: str, comment: str) -> Postmortem:
    pm = await get_pm(ctx, pm_id)
    if pm.status != "in_review":
        raise Conflict("Only postmortems in review can be reviewed", code="invalid_postmortem_state")
    if (
        decision == "approved"
        and pm.author_id == ctx.user_id
        and not orgs.incident_policy(ctx.org).allow_self_approval
    ):
        raise Forbidden("The author cannot approve their own postmortem", code="self_approval")
    if decision == "changes_requested" and len(comment.strip()) < 3:
        raise ValidationFailed("Explain the requested changes")
    ctx.db.add(
        PostmortemReview(
            org_id=ctx.org_id,
            postmortem_id=pm.id,
            reviewer_id=ctx.user_id,
            decision=decision,
            comment=comment,
            version=pm.version,
            created_at=now(),
        )
    )
    if decision == "approved":
        pm.status, pm.approved_by, pm.approved_at = "approved", ctx.user_id, now()
    else:
        pm.status = "changes_requested"
    await audit.record(
        ctx.db,
        f"postmortem.{decision}",
        ctx=ctx,
        resource_type="postmortem",
        resource_id=pm.id,
        metadata={"comment": comment, "version": pm.version},
    )
    return pm


async def publish(ctx: TenantContext, pm_id: uuid.UUID) -> Postmortem:
    pm = await get_pm(ctx, pm_id)
    if pm.status != "approved":
        raise Conflict("Only approved postmortems can be published", code="invalid_postmortem_state")
    pm.status, pm.published_at = "published", now()
    inc = await ctx.db.get(Incident, pm.incident_id)
    if inc:
        await incidents.add_event(
            ctx.db,
            inc,
            "postmortem_published",
            "Postmortem published",
            principal=ctx.principal,
            data={"postmortem_id": str(pm.id)},
        )
    await audit.record(ctx.db, "postmortem.published", ctx=ctx, resource_type="postmortem", resource_id=pm.id)
    return pm


def to_markdown(o: PostmortemOut) -> str:
    def bullets(items: list[str]) -> str:
        return "\n".join(f"- {i}" for i in items) or "_None recorded._"

    hyp = (
        "\n".join(
            f"- **{h.get('statement')}** — confidence {h.get('confidence')}; evidence {', '.join(h.get('supporting_evidence', [])) or 'none'}"
            f" ({h.get('source', 'manual')})\n  {h.get('reasoning', '')}".rstrip()
            for h in o.root_cause_hypotheses
        )
        or "_None recorded._"
    )
    tl = "\n".join(
        f"| {t.get('at', '')[:19].replace('T', ' ')} | {str(t.get('description', '')).replace('|', '/')} | "
        f"{', '.join(t.get('evidence_refs', []))} |"
        for t in o.timeline
    )
    fu = (
        "\n".join(
            f"- [{'x' if f.status == 'done' else ' '}] {f.title} ({f.priority}, owner: "
            f"{f.owner_label or 'unassigned'}, due: {f.due_date or 'n/a'})"
            for f in o.follow_ups
        )
        or "_None recorded._"
    )
    return f"""# {o.title}

Status: **{o.status}** · Version {o.version} · Incident INC-{o.incident_number} ({o.incident_severity})
{"Includes AI-generated content reviewed by humans." if o.ai_generated else ""}

## Summary
{o.summary}

## Impact
{o.impact}

## Timeline (UTC)
| Time | Event | Evidence |
|---|---|---|
{tl}

## Root cause
**Confirmed cause:** {o.confirmed_cause or "_Not confirmed._"}

### Hypotheses considered
{hyp}

## Contributing factors
{bullets(o.contributing_factors)}

## Resolution
{o.resolution}

## Detection gaps
{bullets(o.detection_gaps)}

## Lessons learned
{bullets(o.lessons_learned)}

## Follow-up tasks
{fu}
"""


def to_json(o: PostmortemOut) -> str:
    return json.dumps(o.model_dump(mode="json"), indent=2)


# --- follow-ups --------------------------------------------------------------------------------------------------
async def follow_up_out(ctx: TenantContext, items: list[FollowUpTask]) -> list[FollowUpOut]:
    labels = await orgs.user_labels(ctx.db, {f.owner_id for f in items if f.owner_id})
    inc_ids = {f.incident_id for f in items if f.incident_id}
    nums = (
        rows_to_dict(
            (await ctx.db.execute(select(Incident.id, Incident.number).where(Incident.id.in_(inc_ids)))).all()
        )
        if inc_ids
        else {}
    )
    today = date.today()
    out = []
    for f in items:
        o = FollowUpOut.model_validate(f)
        o.owner_label = labels.get(f.owner_id) if f.owner_id else None
        o.incident_number = nums.get(f.incident_id) if f.incident_id else None
        o.overdue = bool(f.due_date and f.due_date < today and f.status in ("open", "in_progress"))
        out.append(o)
    return out


async def list_follow_ups(
    ctx: TenantContext,
    *,
    status: list[str] | None,
    owner_id: uuid.UUID | None,
    incident_id: uuid.UUID | None,
    overdue: bool,
) -> list[FollowUpOut]:
    stmt: Select[Any] = select(FollowUpTask).where(FollowUpTask.org_id == ctx.org_id)
    if status:
        stmt = stmt.where(FollowUpTask.status.in_(status))
    if owner_id:
        stmt = stmt.where(FollowUpTask.owner_id == owner_id)
    if incident_id:
        stmt = stmt.where(FollowUpTask.incident_id == incident_id)
    if overdue:
        stmt = stmt.where(
            FollowUpTask.due_date < date.today(), FollowUpTask.status.in_(("open", "in_progress"))
        )
    rows = list(
        (
            await ctx.db.execute(
                stmt.order_by(FollowUpTask.due_date.asc().nulls_last(), FollowUpTask.created_at).limit(500)
            )
        ).scalars()
    )
    return await follow_up_out(ctx, rows)


async def create_follow_up(ctx: TenantContext, body: FollowUpIn) -> FollowUpTask:
    await orgs.ensure_member(ctx.db, ctx.org_id, body.owner_id)
    await orgs.ensure_team(ctx.db, ctx.org_id, body.team_id)
    incident_id = body.incident_id
    if body.postmortem_id:
        pm = await get_pm(ctx, body.postmortem_id)
        incident_id = incident_id or pm.incident_id
    if incident_id:
        await incidents.get_incident(ctx.db, ctx.org_id, incident_id)
    f = FollowUpTask(
        org_id=ctx.org_id,
        created_by=ctx.user_id,
        status="open",
        **{**body.model_dump(), "incident_id": incident_id},
    )
    ctx.db.add(f)
    await ctx.db.flush()
    await audit.record(
        ctx.db, "follow_up.created", ctx=ctx, resource_type="follow_up", resource_id=f.id, summary=f.title
    )
    if f.owner_id and f.owner_id != ctx.user_id:
        from app.modules.notifications import service as notifications

        await notifications.notify(
            ctx.db,
            ctx.org_id,
            [f.owner_id],
            "follow_up.assigned",
            f"Follow-up assigned: {f.title}",
            f.description[:300],
            "/follow-ups",
        )
    return f


async def update_follow_up(ctx: TenantContext, fid: uuid.UUID, body: FollowUpUpdate) -> FollowUpTask:
    f = await ctx.db.get(FollowUpTask, fid)
    if f is None or f.org_id != ctx.org_id:
        raise NotFound("Follow-up not found")
    changes = body.model_dump(exclude_unset=True)
    if "owner_id" in changes:
        await orgs.ensure_member(ctx.db, ctx.org_id, changes["owner_id"])
    if "team_id" in changes:
        await orgs.ensure_team(ctx.db, ctx.org_id, changes["team_id"])
    for k, v in changes.items():
        setattr(f, k, v)
    if changes.get("status") == "done":
        f.completed_at = now()
    elif "status" in changes:
        f.completed_at = None
    await audit.record(
        ctx.db,
        "follow_up.updated",
        ctx=ctx,
        resource_type="follow_up",
        resource_id=f.id,
        summary=", ".join(changes),
    )
    return f


async def delete_follow_up(ctx: TenantContext, fid: uuid.UUID) -> None:
    f = await ctx.db.get(FollowUpTask, fid)
    if f is None or f.org_id != ctx.org_id:
        raise NotFound("Follow-up not found")
    await ctx.db.delete(f)
    await audit.record(
        ctx.db, "follow_up.deleted", ctx=ctx, resource_type="follow_up", resource_id=fid, summary=f.title
    )
