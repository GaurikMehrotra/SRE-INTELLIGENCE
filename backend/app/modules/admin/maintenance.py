"""Background governance jobs: data export, retention purge, deleted-organisation purge.

All tenant data is read and deleted inside an RLS-bound session for that org; only the deleted-org purge,
which removes the organisation row itself, runs with ``bypass_rls``.
"""

from __future__ import annotations

import json
import shutil
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import delete, inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import session_scope
from app.core.logging import get_logger
from app.modules.actions.models import ActionRequest
from app.modules.admin.models import ApiKey, DataExport, Integration
from app.modules.ai.models import AIAnalysis, AIRequest
from app.modules.alerts.models import Alert, AlertRule
from app.modules.audit import service as audit
from app.modules.audit.models import AuditEvent
from app.modules.correlation.models import CorrelationRun
from app.modules.deployments.models import Deployment
from app.modules.evaluation.models import EvaluationResult, EvaluationRun
from app.modules.incidents.models import (
    Incident,
    IncidentEvent,
    IncidentEvidence,
    IncidentLink,
    IncidentNote,
    IncidentService,
)
from app.modules.notifications.models import Notification
from app.modules.orgs.models import Membership, Organization, RetentionPolicy, Team, TeamMember
from app.modules.postmortems.models import FollowUpTask, Postmortem, PostmortemReview
from app.modules.runbooks.models import IncidentRunbook, Runbook, RunbookService, RunbookVersion
from app.modules.services.models import DependencyChange, Service, ServiceDependency

log = get_logger(__name__)
BATCH = 1000
EXPORT_TTL = timedelta(days=7)
SECRET_COLUMNS = {"secret_encrypted", "webhook_token_hash", "key_hash", "password_hash", "token_hash"}
EXPORT_MODELS: list[type] = [
    Team,
    TeamMember,
    Service,
    ServiceDependency,
    DependencyChange,
    Deployment,
    AlertRule,
    Alert,
    Incident,
    IncidentService,
    IncidentEvent,
    IncidentNote,
    IncidentEvidence,
    IncidentLink,
    CorrelationRun,
    AIAnalysis,
    AIRequest,
    ActionRequest,
    Postmortem,
    PostmortemReview,
    FollowUpTask,
    Runbook,
    RunbookVersion,
    RunbookService,
    IncidentRunbook,
    Integration,
    ApiKey,
    Notification,
    EvaluationRun,
    EvaluationResult,
    AuditEvent,
]


def now() -> datetime:
    return datetime.now(UTC)


def row_dict(obj: Any) -> dict[str, Any]:
    out = {}
    for attr in inspect(obj).mapper.column_attrs:
        col = attr.columns[0].name
        if col in SECRET_COLUMNS:
            continue
        v = getattr(obj, attr.key)
        out[col] = v.hex() if isinstance(v, bytes) else v
    return out


def org_export_dir(org_id: uuid.UUID) -> Path:
    return Path(get_settings().export_dir) / str(org_id)


# ------------------------------------------------------------------------------------------------------
# Export
# ------------------------------------------------------------------------------------------------------
async def build_export(org_id: uuid.UUID, export_id: uuid.UUID) -> str:
    async with session_scope(org_id=org_id) as db:
        exp = await db.get(DataExport, export_id)
        if exp is None or exp.status != "pending":
            return exp.status if exp else "missing"
        exp.status = "running"
    folder = org_export_dir(org_id)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"sentinel-export-{export_id}.zip"
    try:
        counts: dict[str, int] = {}
        async with session_scope(org_id=org_id) as db:
            org = await db.get(Organization, org_id)
            assert org is not None
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("organization.json", json.dumps(row_dict(org), default=str, indent=2))
                members = (await db.execute(select(Membership).where(Membership.org_id == org_id))).scalars()
                _write(zf, "memberships", [row_dict(m) for m in members], counts)
                for model in EXPORT_MODELS:
                    rows: Any = (await db.execute(select(model).where(model.org_id == org_id))).scalars()  # type: ignore[attr-defined]
                    _write(zf, model.__tablename__, [row_dict(r) for r in rows], counts)  # type: ignore[attr-defined]
                zf.writestr(
                    "manifest.json",
                    json.dumps(
                        {
                            "format": "sentinel-export/1",
                            "organization": org.slug,
                            "generated_at": now().isoformat(),
                            "tables": counts,
                            "notes": "Secrets, password hashes and token hashes are never exported. "
                            "Raw telemetry stays in the observability backends.",
                        },
                        indent=2,
                    ),
                )
        async with session_scope(org_id=org_id) as db:
            exp = await db.get(DataExport, export_id)
            assert exp is not None
            exp.status, exp.file_path, exp.size_bytes = "completed", str(path), path.stat().st_size
            exp.completed_at, exp.expires_at = now(), now() + EXPORT_TTL
            await audit.record(
                db,
                "org.export_completed",
                org_id=org_id,
                actor_type="system",
                resource_type="data_export",
                resource_id=export_id,
                summary=f"{sum(counts.values())} rows in {len(counts)} tables",
            )
        return "completed"
    except Exception as exc:
        log.exception("export_failed", export_id=str(export_id))
        path.unlink(missing_ok=True)
        async with session_scope(org_id=org_id) as db:
            exp = await db.get(DataExport, export_id)
            if exp is not None:
                exp.status, exp.error = "failed", f"{type(exc).__name__}: {str(exc)[:500]}"
        return "failed"


def _write(zf: zipfile.ZipFile, name: str, rows: list[dict[str, Any]], counts: dict[str, int]) -> None:
    counts[name] = len(rows)
    zf.writestr(f"{name}.jsonl", "".join(json.dumps(r, default=str) + "\n" for r in rows))


# ------------------------------------------------------------------------------------------------------
# Retention purge (per org)
# ------------------------------------------------------------------------------------------------------
async def _batched_delete(db: AsyncSession, model: Any, *where: Any) -> int:
    total = 0
    while True:
        ids = list((await db.execute(select(model.id).where(*where).limit(BATCH))).scalars())
        if not ids:
            return total
        await db.execute(delete(model).where(model.id.in_(ids)))
        total += len(ids)
        if len(ids) < BATCH:
            return total


async def purge_org(db: AsyncSession, org: Organization) -> dict[str, int]:
    pol = await db.get(RetentionPolicy, org.id)
    if pol is None:
        pol = RetentionPolicy(org_id=org.id, updated_at=now())
        db.add(pol)
        await db.flush()
    t = now()
    done = ("resolved", "closed")
    old_incident = Incident.status.in_(done), Incident.org_id == org.id
    removed: dict[str, int] = {}
    removed["incidents"] = await _batched_delete(
        db,
        Incident,
        *old_incident,
        Incident.resolved_at.is_not(None),
        Incident.resolved_at < t - timedelta(days=pol.incidents_days),
    )
    snap_cut = t - timedelta(days=pol.evidence_snapshot_days)
    closed_ids = select(Incident.id).where(*old_incident, Incident.resolved_at < snap_cut)
    res = await db.execute(
        update(IncidentEvidence)
        .where(
            IncidentEvidence.incident_id.in_(closed_ids),
            IncidentEvidence.snapshot_purged.is_(False),
        )
        .values(data={}, snapshot_purged=True)
    )
    removed["evidence_snapshots"] = res.rowcount or 0
    removed["alerts"] = await _batched_delete(
        db,
        Alert,
        Alert.org_id == org.id,
        Alert.status == "resolved",
        Alert.resolved_at < t - timedelta(days=pol.alerts_days),
    )
    ai_cut = t - timedelta(days=pol.ai_requests_days)
    removed["ai_analyses"] = await _batched_delete(
        db, AIAnalysis, AIAnalysis.org_id == org.id, AIAnalysis.created_at < ai_cut
    )
    removed["ai_requests"] = await _batched_delete(
        db, AIRequest, AIRequest.org_id == org.id, AIRequest.created_at < ai_cut
    )
    removed["audit_events"] = await _batched_delete(
        db,
        AuditEvent,
        AuditEvent.org_id == org.id,
        AuditEvent.created_at < t - timedelta(days=pol.audit_days),
    )
    from app.modules.services.models import ServiceHealthSnapshot

    removed["health_snapshots"] = await _batched_delete(
        db,
        ServiceHealthSnapshot,
        ServiceHealthSnapshot.org_id == org.id,
        ServiceHealthSnapshot.captured_at < t - timedelta(days=pol.health_snapshots_days),
    )
    removed["evaluation_runs"] = await _batched_delete(
        db,
        EvaluationRun,
        EvaluationRun.org_id == org.id,
        EvaluationRun.status.in_(("completed", "failed", "cancelled")),
        EvaluationRun.created_at < t - timedelta(days=pol.evaluation_days),
    )
    expired = list(
        (
            await db.execute(
                select(DataExport).where(
                    DataExport.org_id == org.id,
                    DataExport.expires_at < t,
                    DataExport.file_path.is_not(None),
                )
            )
        ).scalars()
    )
    for exp in expired:
        Path(exp.file_path).unlink(missing_ok=True)  # type: ignore[arg-type]
        exp.file_path, exp.status = None, "expired"
    removed["export_files"] = len(expired)
    pol.last_purge_at = t
    for category, n in removed.items():
        if n:
            await audit.record(
                db,
                "retention.purged",
                org_id=org.id,
                actor_type="system",
                actor_label="SENTINEL retention",
                resource_type=category,
                summary=f"{n} {category.replace('_', ' ')} removed by retention policy",
                metadata={"count": n},
            )
    return removed


# ------------------------------------------------------------------------------------------------------
# Deleted organisations
# ------------------------------------------------------------------------------------------------------
async def purge_deleted_orgs() -> list[str]:
    grace = timedelta(days=get_settings().org_deletion_grace_days)
    async with session_scope(bypass_rls=True) as db:
        due = list(
            (
                await db.execute(
                    select(Organization).where(
                        Organization.status == "pending_deletion",
                        Organization.deletion_requested_at < now() - grace,
                    )
                )
            ).scalars()
        )
        purged = []
        for org in due:
            slug, org_id, requested_by = org.slug, org.id, org.deletion_requested_by
            shutil.rmtree(org_export_dir(org_id), ignore_errors=True)
            db.expunge(org)
            # Core DELETE: every tenant table cascades on organizations.id at the database level.
            await db.execute(delete(Organization).where(Organization.id == org_id))
            await audit.record(
                db,
                "org.purged",
                org_id=None,
                actor_type="system",
                actor_label="SENTINEL retention",
                resource_type="organization",
                resource_id=org_id,
                summary="Organisation and all tenant data permanently deleted after the grace period",
                metadata={"slug": slug, "requested_by": str(requested_by) if requested_by else None},
            )
            purged.append(slug)
        return purged
