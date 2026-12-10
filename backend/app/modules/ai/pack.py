"""Evidence pack: the only data an LLM ever sees. Redacted, truncated, injection-scanned, ranked."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import rows_to_dict
from app.core.redaction import injection_scan, redact_text, redact_value
from app.modules.correlation.models import CorrelationRun
from app.modules.correlation.service import latest_succeeded
from app.modules.incidents.models import Incident, IncidentEvent, IncidentEvidence, IncidentNote
from app.modules.services.models import Service

MAX_ITEMS = 40
ITEM_CHARS = 900
DATA_KEYS = {
    "metric": ("signal", "unit", "target", "baseline_mean", "peak", "last", "zscore", "relative_change"),
    "log": ("count", "signature", "first_seen", "last_seen", "samples"),
    "trace": ("trace_id", "duration_ms", "error_spans", "services", "culprit_service", "culprit_span"),
    "deployment": ("version", "previous_version", "status", "commit_sha", "source"),
    "alert": ("severity", "signal", "value", "threshold", "status", "occurrences"),
    "dependency": ("change", "target"),
}


@dataclass
class PackItem:
    ref: str
    kind: str
    source: str
    service: str | None
    time: str | None
    title: str
    summary: str
    excerpt: str
    suspicious: bool
    anomalous: bool
    flags: list[str]


@dataclass
class EvidencePack:
    incident: dict[str, Any]
    items: list[PackItem]
    correlation: dict[str, Any] | None
    run_id: Any
    notes: list[dict[str, str]] = field(default_factory=list)
    timeline: list[dict[str, str]] = field(default_factory=list)

    @property
    def refs(self) -> set[str]:
        return {i.ref for i in self.items}

    def kind_of(self, ref: str) -> str | None:
        return next((i.kind for i in self.items if i.ref == ref), None)

    @property
    def sufficient(self) -> bool:
        return bool(self.correlation and self.correlation.get("sufficiency", {}).get("sufficient"))


def _excerpt(kind: str, data: dict[str, Any]) -> str:
    keys = DATA_KEYS.get(kind)
    subset = {k: data[k] for k in keys if k in data} if keys else {}
    if kind == "log" and "samples" in subset:
        subset["samples"] = [
            {"t": s.get("timestamp"), "msg": str(s.get("message", ""))[:240]} for s in subset["samples"][:2]
        ]
    text = json.dumps(redact_value(subset), default=str, separators=(",", ":"))
    return text[:ITEM_CHARS]


async def build(db: AsyncSession, inc: Incident) -> EvidencePack:
    run: CorrelationRun | None = await latest_succeeded(db, inc.id)
    names = rows_to_dict(
        (await db.execute(select(Service.id, Service.name).where(Service.org_id == inc.org_id))).all()
    )
    rows = list(
        (await db.execute(select(IncidentEvidence).where(IncidentEvidence.incident_id == inc.id))).scalars()
    )
    rows = [e for e in rows if "irrelevant" not in (e.flags or [])]
    top_refs: set[str] = set()
    if run:
        for c in run.candidate_causes[:3]:
            top_refs |= set(c.get("supporting_refs", []))
    rows.sort(key=lambda e: (not e.pinned, e.ref not in top_refs, not e.is_anomalous, -e.score, e.ref))
    items = []
    for e in rows[:MAX_ITEMS]:
        raw = f"{e.title}\n{e.summary}\n{json.dumps(e.data, default=str)[:4000]}"
        items.append(
            PackItem(
                ref=e.ref,
                kind=e.kind,
                source=e.source,
                service=names.get(e.service_id) if e.service_id else None,
                time=e.occurred_at.isoformat() if e.occurred_at else None,
                title=redact_text(e.title, 300),
                summary=redact_text(e.summary, 400),
                excerpt="" if e.snapshot_purged else _excerpt(e.kind, e.data),
                suspicious=injection_scan(raw) or bool(e.data.get("suspicious")),
                anomalous=e.is_anomalous,
                flags=list(e.flags or []),
            )
        )
    items.sort(key=lambda i: int(i.ref[1:]) if i.ref[1:].isdigit() else 0)
    notes = [
        {"kind": n.kind, "at": n.created_at.isoformat(), "text": redact_text(n.body, 500)}
        for n in (
            await db.execute(
                select(IncidentNote)
                .where(IncidentNote.incident_id == inc.id)
                .order_by(IncidentNote.created_at.desc())
                .limit(10)
            )
        ).scalars()
    ]
    events = [
        {"at": ev.occurred_at.isoformat(), "kind": ev.kind, "text": redact_text(ev.summary, 240)}
        for ev in (
            await db.execute(
                select(IncidentEvent)
                .where(IncidentEvent.incident_id == inc.id)
                .order_by(IncidentEvent.occurred_at.desc())
                .limit(30)
            )
        ).scalars()
    ]
    correlation = None
    if run:
        correlation = {
            "onset_at": run.onset_at.isoformat() if run.onset_at else None,
            "services_considered": run.services_considered,
            "candidate_causes": [
                {
                    k: c.get(k)
                    for k in (
                        "service",
                        "kind",
                        "score",
                        "rationale",
                        "supporting_refs",
                        "contradicting_refs",
                    )
                }
                for c in run.candidate_causes[:5]
            ],
            "gaps": [g.get("detail") for g in run.gaps][:15],
            "contradictions": [
                {"detail": c.get("detail"), "refs": c.get("refs")} for c in run.contradictions
            ][:10],
            "sufficiency": run.sufficiency,
        }
    return EvidencePack(
        incident={
            "number": inc.number,
            "title": redact_text(inc.title, 300),
            "severity": inc.severity,
            "status": inc.status,
            "started_at": inc.started_at.isoformat(),
            "detected_at": inc.detected_at.isoformat(),
            "resolved_at": inc.resolved_at.isoformat() if inc.resolved_at else None,
            "description": redact_text(inc.description, 1000),
        },
        items=items,
        correlation=correlation,
        run_id=run.id if run else None,
        notes=list(reversed(notes)),
        timeline=list(reversed(events)),
    )
