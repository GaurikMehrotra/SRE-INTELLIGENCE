"""Action requests: propose → (approve | reject | cancel) → execute → record outcome.

Diagnostics run immediately for users with ``actions:run_diagnostic`` and their result is attached to the incident
as evidence. Remediations always wait for a *different* human approver and then run on the ``actions`` queue,
for real only against ``is_sandbox`` services through the sandbox controller, otherwise as a simulation.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import decrypt_secret
from app.core.db import after_commit
from app.core.deps import TenantContext
from app.core.errors import AppError, Conflict, Forbidden, NotFound, ValidationFailed
from app.core.http import ensure_safe_target, request_with_retries
from app.core.metrics import ACTIONS_EXECUTED
from app.core.pagination import PageParams, paginate
from app.core.rbac import P, Role
from app.core.redaction import redact_value
from app.modules.actions import catalog, diagnostics
from app.modules.actions.models import ActionRequest
from app.modules.actions.schemas import ActionOut, ActionProposal
from app.modules.admin.models import Integration
from app.modules.ai.models import AIAnalysis
from app.modules.audit import service as audit
from app.modules.incidents import service as incidents
from app.modules.incidents.models import Incident, IncidentEvidence
from app.modules.notifications import service as notifications
from app.modules.orgs import flags
from app.modules.orgs import service as orgs
from app.modules.orgs.models import Organization
from app.modules.services.models import Service

RESULT_CHARS = 60_000


def now() -> datetime:
    return datetime.now(UTC)


async def get_action(ctx: TenantContext, action_id: uuid.UUID) -> ActionRequest:
    a = await ctx.db.get(ActionRequest, action_id)
    if a is None or a.org_id != ctx.org_id:
        raise NotFound("Action not found")
    return a


def _can_approve(ctx: TenantContext, a: ActionRequest) -> bool:
    if a.status != "pending_approval" or not ctx.can(P.ACTIONS_APPROVE) or ctx.user_id is None:
        return False
    if a.proposed_by == ctx.user_id and not orgs.incident_policy(ctx.org).allow_self_approval:
        return False
    return not (a.proposed_by_type == "ai" and a.proposed_by == ctx.user_id)


def to_out(ctx: TenantContext, items: list[ActionRequest]) -> list[ActionOut]:
    out = []
    for a in items:
        o = ActionOut.model_validate(a)
        o.can_approve = _can_approve(ctx, a)
        out.append(o)
    return out


async def list_actions(
    ctx: TenantContext,
    params: PageParams,
    *,
    incident_id: uuid.UUID | None,
    status: list[str] | None,
    category: str | None,
) -> tuple[list[ActionOut], int]:
    stmt: Select[Any] = select(ActionRequest).where(ActionRequest.org_id == ctx.org_id)
    if incident_id:
        stmt = stmt.where(ActionRequest.incident_id == incident_id)
    if status:
        stmt = stmt.where(ActionRequest.status.in_(status))
    if category:
        stmt = stmt.where(ActionRequest.category == category)
    rows, total = await paginate(ctx.db, stmt.order_by(ActionRequest.created_at.desc()), params)
    return to_out(ctx, rows), total


def _bounded(result: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(redact_value(result, max_len=4000), default=str)
    if len(text) <= RESULT_CHARS:
        return json.loads(text)
    return {"truncated": True, "preview": text[:RESULT_CHARS]}


async def _attach_evidence(
    db: AsyncSession, inc: Incident, a: ActionRequest, summary: str, service_id: uuid.UUID | None
) -> IncidentEvidence:
    fp = hashlib.sha256(f"action:{a.id}".encode()).hexdigest()[:32]
    ev = IncidentEvidence(
        org_id=inc.org_id,
        incident_id=inc.id,
        ref=await incidents.next_evidence_ref(db, inc.id),
        kind="diagnostic" if a.category == "diagnostic" else "action",
        source="action",
        title=f"{catalog.CATALOG[a.action_type].label}: {summary}"[:400],
        summary=summary,
        service_id=service_id,
        occurred_at=a.completed_at,
        query={"type": "action", "action_id": str(a.id), "action_type": a.action_type, "params": a.params},
        data={"result": a.result if len(json.dumps(a.result, default=str)) < 8000 else {"truncated": True}},
        score=0.3,
        is_anomalous=False,
        fingerprint=fp,
        pinned=False,
        added_by_type="system",
        collected_at=now(),
    )
    db.add(ev)
    await db.flush()
    return ev


async def propose(ctx: TenantContext, body: ActionProposal) -> ActionRequest:
    try:
        spec, params = catalog.validate_params(body.action_type, body.params)
    except KeyError:
        raise ValidationFailed(
            f"Unknown action {body.action_type!r}",
            code="unknown_action",
            details={"catalog": sorted(catalog.CATALOG)},
        ) from None
    except PydanticValidationError as exc:
        raise ValidationFailed(
            "Invalid action parameters", details={"errors": exc.errors(include_url=False)}
        ) from None
    ctx.require(P.ACTIONS_RUN_DIAGNOSTIC if spec.category == "diagnostic" else P.ACTIONS_PROPOSE)
    inc = await incidents.get_incident(ctx.db, ctx.org_id, body.incident_id) if body.incident_id else None
    if inc is not None and inc.status == "closed":
        raise Conflict("Closed incidents are read-only", code="incident_closed")
    svc = None
    if params.get("service"):
        svc = (
            await ctx.db.execute(
                select(Service).where(Service.org_id == ctx.org_id, Service.name == params["service"])
            )
        ).scalar_one_or_none()
        if svc is None:
            raise ValidationFailed(f"Service {params['service']!r} is not registered")
    proposed_type = "api_key" if ctx.principal.kind == "api_key" else "user"
    if body.ai_analysis_id:
        an = await ctx.db.get(AIAnalysis, body.ai_analysis_id)
        if an is None or an.org_id != ctx.org_id:
            raise ValidationFailed("Unknown AI analysis")
        proposed_type = "ai"
    mode = "read_only"
    if spec.category == "remediation":
        sandbox_ok = (
            spec.sandbox_endpoint is not None
            and svc is not None
            and svc.is_sandbox
            and await flags.is_enabled(ctx.db, ctx.org_id, "sandbox_remediation")
            and await sandbox_target(ctx.db, ctx.org_id) is not None
        )
        mode = "sandbox" if sandbox_ok else "simulate"
    a = ActionRequest(
        org_id=ctx.org_id,
        incident_id=inc.id if inc else None,
        action_type=spec.type,
        category=spec.category,
        mode=mode,
        risk_level=spec.risk_level,
        params=params,
        status="executing" if spec.category == "diagnostic" else "pending_approval",
        justification=body.justification,
        proposed_by_type=proposed_type,
        proposed_by=ctx.principal.actor_id,
        proposed_by_label=ctx.principal.label
        + (" (from AI recommendation)" if proposed_type == "ai" else ""),
        ai_analysis_id=body.ai_analysis_id,
    )
    ctx.db.add(a)
    await ctx.db.flush()
    await audit.record(
        ctx.db,
        f"action.{'run' if spec.category == 'diagnostic' else 'proposed'}",
        ctx=ctx,
        resource_type="action",
        resource_id=a.id,
        summary=f"{spec.label} {params}",
        metadata={"mode": mode, "incident_id": str(inc.id) if inc else None},
    )
    if spec.category == "diagnostic":
        a.executed_by, a.started_at = ctx.user_id, now()
        try:
            summary, result = await diagnostics.run(ctx, spec.type, params)
            a.status, a.result, a.outcome_summary = "succeeded", _bounded(result), summary
        except AppError as exc:
            a.status, a.error, a.outcome_summary = "failed", exc.message, f"Failed: {exc.message}"
        a.completed_at = now()
        ACTIONS_EXECUTED.labels(spec.type, a.status).inc()
        if inc is not None:
            ev = (
                await _attach_evidence(ctx.db, inc, a, a.outcome_summary, svc.id if svc else None)
                if a.status == "succeeded"
                else None
            )
            a.evidence_id = ev.id if ev else None
            await incidents.add_event(
                ctx.db,
                inc,
                "diagnostic_run",
                f"{spec.label}: {a.outcome_summary}" + (f" [{ev.ref}]" if ev else ""),
                principal=ctx.principal,
                data={"action_id": str(a.id)},
            )
        return a
    if inc is not None:
        await incidents.add_event(
            ctx.db,
            inc,
            "action_proposed",
            f"Remediation proposed: {spec.label} {params} ({mode}) — awaiting approval",
            principal=ctx.principal,
            data={"action_id": str(a.id), "mode": mode},
        )
    approvers = [
        u
        for u in await notifications.members_with_roles(
            ctx.db,
            ctx.org_id,
            [Role.OWNER.value, Role.ADMIN.value, Role.INCIDENT_COMMANDER.value, Role.SRE_ENGINEER.value],
        )
        if u != ctx.user_id
    ]
    await notifications.notify(
        ctx.db,
        ctx.org_id,
        approvers,
        "action.approval_requested",
        f"Approval needed: {spec.label} on {params.get('service', '')}",
        body.justification[:500],
        f"/actions/{a.id}",
    )
    return a


async def approve(ctx: TenantContext, action_id: uuid.UUID, comment: str) -> ActionRequest:
    a = await get_action(ctx, action_id)
    if a.status != "pending_approval":
        raise Conflict(f"Action is {a.status}", code="invalid_action_state")
    if ctx.user_id is None:
        raise Forbidden("Only a human user can approve remediation")
    if a.proposed_by == ctx.user_id and (
        a.proposed_by_type == "ai" or not orgs.incident_policy(ctx.org).allow_self_approval
    ):
        raise Forbidden("Four-eyes rule: the proposer cannot approve their own action", code="self_approval")
    a.status, a.reviewed_by, a.reviewed_at, a.review_comment = "approved", ctx.user_id, now(), comment or None
    await audit.record(
        ctx.db,
        "action.approved",
        ctx=ctx,
        resource_type="action",
        resource_id=a.id,
        summary=f"{a.action_type} {a.params} ({a.mode})",
        metadata={"comment": comment},
    )
    if a.incident_id:
        inc = await ctx.db.get(Incident, a.incident_id)
        if inc:
            await incidents.add_event(
                ctx.db,
                inc,
                "action_approved",
                f"Approved: {catalog.CATALOG[a.action_type].label} ({a.mode})",
                principal=ctx.principal,
                data={"action_id": str(a.id)},
            )
    aid, oid = str(a.id), str(ctx.org_id)

    def _send() -> None:
        from app.workers.celery_app import celery_app

        celery_app.send_task("sentinel.actions.execute", args=[oid, aid])

    after_commit(ctx.db, _send)
    return a


async def reject(ctx: TenantContext, action_id: uuid.UUID, comment: str) -> ActionRequest:
    a = await get_action(ctx, action_id)
    if a.status != "pending_approval":
        raise Conflict(f"Action is {a.status}", code="invalid_action_state")
    if len(comment.strip()) < 3:
        raise ValidationFailed("A reason is required to reject an action")
    a.status, a.reviewed_by, a.reviewed_at, a.review_comment = "rejected", ctx.user_id, now(), comment
    await audit.record(
        ctx.db,
        "action.rejected",
        ctx=ctx,
        resource_type="action",
        resource_id=a.id,
        summary=a.action_type,
        metadata={"comment": comment},
    )
    if a.incident_id and (inc := await ctx.db.get(Incident, a.incident_id)):
        await incidents.add_event(
            ctx.db,
            inc,
            "action_rejected",
            f"Rejected {a.action_type}: {comment}",
            principal=ctx.principal,
            data={"action_id": str(a.id)},
        )
    return a


async def cancel(ctx: TenantContext, action_id: uuid.UUID) -> ActionRequest:
    a = await get_action(ctx, action_id)
    if a.status not in ("pending_approval", "approved"):
        raise Conflict(f"Action is {a.status}", code="invalid_action_state")
    if a.proposed_by != ctx.principal.actor_id and not ctx.can(P.ACTIONS_APPROVE):
        raise Forbidden("Only the proposer or an approver can cancel")
    a.status = "cancelled"
    await audit.record(ctx.db, "action.cancelled", ctx=ctx, resource_type="action", resource_id=a.id)
    return a


# --- execution (worker) -------------------------------------------------------------------------------------------
async def sandbox_target(db: AsyncSession, org_id: uuid.UUID) -> tuple[str, str | None] | None:
    """Sandbox controller URL + token: org ``sandbox_controller`` integration, else platform default."""
    integ = (
        (
            await db.execute(
                select(Integration)
                .where(
                    Integration.org_id == org_id,
                    Integration.kind == "sandbox_controller",
                    Integration.enabled.is_(True),
                )
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if integ is not None and integ.config.get("base_url"):
        return str(integ.config["base_url"]).rstrip("/"), decrypt_secret(integ.secret_encrypted)
    s = get_settings()
    if s.allow_platform_defaults and s.sandbox_controller_url:
        tok = s.sandbox_controller_token.get_secret_value() if s.sandbox_controller_token else None
        return s.sandbox_controller_url.rstrip("/"), tok
    return None


def simulate(a: ActionRequest, svc: Service | None) -> tuple[str, dict[str, Any]]:
    spec = catalog.CATALOG[a.action_type]
    if spec.sandbox_endpoint is None:
        reason = "this action has no executor; SENTINEL only simulates it"
    elif svc is not None and not svc.is_sandbox:
        reason = "service is not a sandbox service"
    else:
        reason = "sandbox execution is unavailable"
    plan = {
        "simulated": True,
        "reason": reason,
        "would_call": spec.sandbox_endpoint,
        "target": a.params,
        "expected_effect": spec.description,
        "rollback_plan": "Re-deploy the previous version"
        if a.action_type != "rollback_deployment"
        else "Roll forward to the version that was replaced",
        "verification": [
            f"check_service_health {{'service': '{a.params.get('service')}'}}",
            "Watch error rate and p95 latency for 10 minutes",
        ],
    }
    return f"Simulated {spec.label} on {a.params.get('service')}: no change was made ({reason})", plan


async def execute(
    db: AsyncSession,
    org: Organization,
    action_id: uuid.UUID,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ActionRequest:
    a = await db.get(ActionRequest, action_id)
    if a is None or a.status != "approved":
        raise Conflict("Action is not approved", code="invalid_action_state")
    spec = catalog.CATALOG[a.action_type]
    svc = (
        await db.execute(
            select(Service).where(Service.org_id == org.id, Service.name == a.params.get("service"))
        )
    ).scalar_one_or_none()
    a.status, a.started_at, a.executed_by = "executing", now(), a.reviewed_by
    await db.flush()
    try:
        target = await sandbox_target(db, org.id)
        if (
            a.mode == "sandbox"
            and spec.sandbox_endpoint
            and svc is not None
            and svc.is_sandbox
            and target is not None
            and await flags.is_enabled(db, org.id, "sandbox_remediation")
        ):
            base, token = target
            await ensure_safe_target(base)
            payload: dict[str, Any] = {"service": svc.name}
            if a.params.get("fault_type"):
                payload["fault_type"] = a.params["fault_type"]
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            async with httpx.AsyncClient(timeout=30.0, transport=transport) as client:
                resp = await request_with_retries(
                    client,
                    "POST",
                    f"{base}{spec.sandbox_endpoint}",
                    retries=1,
                    backend="sandbox controller",
                    json=payload,
                    headers=headers,
                )
            if resp.status_code >= 300:
                raise AppError(f"Sandbox controller returned HTTP {resp.status_code}: {resp.text[:200]}")
            result = resp.json()
            a.result = _bounded(result)
            a.outcome_summary = f"{spec.label} on {svc.name}: {result.get('result', 'done')}"
            a.status = "succeeded"
        else:
            a.mode = "simulate"
            a.outcome_summary, plan = simulate(a, svc)
            a.result = plan
            a.status = "succeeded"
    except AppError as exc:
        a.status, a.error, a.outcome_summary = "failed", exc.message, f"Failed: {exc.message}"
    a.completed_at = now()
    ACTIONS_EXECUTED.labels(a.action_type, a.status).inc()
    await audit.record(
        db,
        f"action.{a.status}",
        org_id=org.id,
        actor_type="system",
        actor_label="SENTINEL actions",
        resource_type="action",
        resource_id=a.id,
        summary=a.outcome_summary,
        metadata={"mode": a.mode},
    )
    if a.incident_id and (inc := await db.get(Incident, a.incident_id)):
        ev = await _attach_evidence(db, inc, a, a.outcome_summary, svc.id if svc else None)
        a.evidence_id = ev.id
        await incidents.add_event(
            db,
            inc,
            "action_executed",
            f"{a.outcome_summary} [{ev.ref}]",
            actor_type="system",
            actor_label="SENTINEL actions",
            data={"action_id": str(a.id), "mode": a.mode, "status": a.status},
        )
    return a
