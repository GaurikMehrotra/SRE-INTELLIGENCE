from __future__ import annotations

import hashlib
import uuid
from typing import Any

IGNORED_LABELS = {
    "severity",
    "sentinel_tenant",
    "sentinel_auto_incident",
    "instance",
    "job",
    "prometheus",
    "receiver",
    "__name__",
}


def fingerprint(org_id: uuid.UUID, source: str, key: str, service: str | None, labels: dict[str, Any]) -> str:
    """sha256(org | source | rule-or-alertname | service | sorted identifying labels)[:32] (DOMAIN_RULES §3)."""
    ident = sorted((str(k), str(v)) for k, v in labels.items() if k not in IGNORED_LABELS)
    raw = "|".join([str(org_id), source, key, service or "", ";".join(f"{k}={v}" for k, v in ident)])
    return hashlib.sha256(raw.encode()).hexdigest()[:32]
