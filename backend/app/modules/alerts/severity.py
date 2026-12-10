"""Deterministic severity classification (docs/architecture/DOMAIN_RULES.md §4)."""

from __future__ import annotations

from dataclasses import dataclass, field

SEVERITIES = ("SEV-1", "SEV-2", "SEV-3", "SEV-4")
LABEL_MAP = {
    "critical": "SEV-1",
    "page": "SEV-1",
    "sev1": "SEV-1",
    "sev-1": "SEV-1",
    "p1": "SEV-1",
    "high": "SEV-2",
    "error": "SEV-2",
    "major": "SEV-2",
    "sev2": "SEV-2",
    "sev-2": "SEV-2",
    "p2": "SEV-2",
    "warning": "SEV-3",
    "warn": "SEV-3",
    "medium": "SEV-3",
    "minor": "SEV-3",
    "sev3": "SEV-3",
    "sev-3": "SEV-3",
    "p3": "SEV-3",
    "info": "SEV-4",
    "low": "SEV-4",
    "none": "SEV-4",
    "sev4": "SEV-4",
    "sev-4": "SEV-4",
    "p4": "SEV-4",
}
USER_FACING_SIGNALS = {"error_rate", "availability", "latency_p95", "latency_p99"}
MAGNITUDE_BUMP = 3.0
BLAST_BUMP_SERVICES = 3


def rank(sev: str) -> int:
    """1 (most severe) .. 4."""
    return SEVERITIES.index(sev) + 1 if sev in SEVERITIES else 4


def most_severe(*sevs: str | None) -> str:
    present = [s for s in sevs if s in SEVERITIES]
    return min(present, key=rank) if present else "SEV-4"


def from_label(value: str | None, default: str = "SEV-3") -> str:
    if not value:
        return default
    v = value.strip().lower()
    if value.strip().upper() in SEVERITIES:
        return value.strip().upper()
    return LABEL_MAP.get(v, default)


def magnitude(value: float | None, threshold: float | None, comparator: str | None) -> float | None:
    if value is None or threshold is None or comparator is None:
        return None
    if comparator in ("gt", "gte"):
        return value / threshold if threshold > 0 else None
    if comparator in ("lt", "lte"):
        return threshold / value if value > 0 else float("inf")
    return None


@dataclass
class SeverityInput:
    base: str
    tier: int | None = None
    signal: str | None = None
    value: float | None = None
    threshold: float | None = None
    comparator: str | None = None
    impacted_services: int = 0


@dataclass
class SeverityResult:
    severity: str
    base: str
    bump: int
    reasons: list[str] = field(default_factory=list)


def classify(inp: SeverityInput) -> SeverityResult:
    base = inp.base if inp.base in SEVERITIES else "SEV-3"
    reasons = [f"Base severity {base}"]
    bump = 0
    if inp.tier == 1 and inp.signal in USER_FACING_SIGNALS:
        bump += 1
        reasons.append("Tier-1 service with a user-facing signal (+1)")
    mag = magnitude(inp.value, inp.threshold, inp.comparator)
    if mag is not None and mag >= MAGNITUDE_BUMP:
        bump += 1
        reasons.append(f"Breach magnitude {min(mag, 999):.1f}x threshold ≥ {MAGNITUDE_BUMP}x (+1)")
    if inp.impacted_services >= BLAST_BUMP_SERVICES:
        bump += 1
        reasons.append(
            f"{inp.impacted_services} upstream services in blast radius ≥ {BLAST_BUMP_SERVICES} (+1)"
        )
    applied = min(bump, 2)
    if bump > 2:
        reasons.append("Escalation capped at 2 levels")
    sev = SEVERITIES[max(0, rank(base) - 1 - applied)]
    return SeverityResult(severity=sev, base=base, bump=applied, reasons=reasons)
