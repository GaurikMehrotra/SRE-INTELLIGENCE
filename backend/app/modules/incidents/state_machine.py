"""Incident lifecycle (DOMAIN_RULES §6). Pure functions: no I/O, fully deterministic."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.rbac import P

TRANSITIONS: dict[str, set[str]] = {
    "triggered": {"acknowledged", "investigating", "resolved"},
    "acknowledged": {"investigating", "resolved"},
    "investigating": {"identified", "monitoring", "resolved"},
    "identified": {"investigating", "monitoring", "resolved"},
    "monitoring": {"investigating", "identified", "resolved"},
    "resolved": {"investigating", "closed"},
    "closed": set(),
}
COMMAND_TRANSITIONS = {("resolved", "investigating"), ("resolved", "closed")}
TERMINAL = {"resolved", "closed"}


@dataclass(frozen=True)
class TransitionCheck:
    allowed: bool
    permission: P
    reason: str | None = None
    needs_resolution_summary: bool = False
    needs_reason: bool = False
    is_reopen: bool = False


def check(current: str, target: str) -> TransitionCheck:
    if current == target:
        return TransitionCheck(False, P.INCIDENTS_WRITE, f"Incident is already {current}")
    if target not in TRANSITIONS.get(current, set()):
        allowed = ", ".join(sorted(TRANSITIONS.get(current, set()))) or "none"
        return TransitionCheck(
            False, P.INCIDENTS_WRITE, f"Cannot move from {current} to {target} (allowed: {allowed})"
        )
    perm = (
        P.INCIDENTS_COMMAND
        if (current, target) in COMMAND_TRANSITIONS or target == "resolved"
        else P.INCIDENTS_WRITE
    )
    return TransitionCheck(
        True,
        perm,
        needs_resolution_summary=target == "resolved",
        needs_reason=(current, target) == ("resolved", "investigating"),
        is_reopen=(current, target) == ("resolved", "investigating"),
    )


def allowed_targets(current: str) -> list[str]:
    return sorted(TRANSITIONS.get(current, set()))
