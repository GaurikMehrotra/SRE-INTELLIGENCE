"""Role-based access control: roles, permissions and the role → permission matrix.

The matrix is the single source of truth for authorisation and mirrors docs/security/SECURITY_MODEL.md.
"""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    INCIDENT_COMMANDER = "incident_commander"
    SRE_ENGINEER = "sre_engineer"
    ENGINEER = "engineer"
    OBSERVER = "observer"


ROLE_LABELS = {
    Role.OWNER: "Owner",
    Role.ADMIN: "Administrator",
    Role.INCIDENT_COMMANDER: "Incident Commander",
    Role.SRE_ENGINEER: "SRE Engineer",
    Role.ENGINEER: "Engineer",
    Role.OBSERVER: "Observer",
}

ROLE_RANK = {
    Role.OWNER: 100,
    Role.ADMIN: 90,
    Role.INCIDENT_COMMANDER: 70,
    Role.SRE_ENGINEER: 60,
    Role.ENGINEER: 40,
    Role.OBSERVER: 10,
}


class P(StrEnum):
    ORG_READ = "org:read"
    ORG_UPDATE = "org:update"
    ORG_DELETE = "org:delete"
    MEMBERS_READ = "members:read"
    MEMBERS_MANAGE = "members:manage"
    TEAMS_MANAGE = "teams:manage"
    SERVICES_READ = "services:read"
    SERVICES_WRITE = "services:write"
    TELEMETRY_READ = "telemetry:read"
    DEPLOYMENTS_WRITE = "deployments:write"
    ALERTS_READ = "alerts:read"
    ALERTS_MANAGE = "alerts:manage"
    ALERT_RULES_WRITE = "alert_rules:write"
    INCIDENTS_READ = "incidents:read"
    INCIDENTS_WRITE = "incidents:write"
    INCIDENTS_COMMAND = "incidents:command"
    AI_INVOKE = "ai:invoke"
    ACTIONS_PROPOSE = "actions:propose"
    ACTIONS_RUN_DIAGNOSTIC = "actions:run_diagnostic"
    ACTIONS_APPROVE = "actions:approve"
    POSTMORTEMS_WRITE = "postmortems:write"
    POSTMORTEMS_APPROVE = "postmortems:approve"
    RUNBOOKS_READ = "runbooks:read"
    RUNBOOKS_WRITE = "runbooks:write"
    EVALUATION_READ = "evaluation:read"
    EVALUATION_RUN = "evaluation:run"
    AUDIT_READ = "audit:read"
    INTEGRATIONS_MANAGE = "integrations:manage"
    API_KEYS_MANAGE = "api_keys:manage"
    USAGE_READ = "usage:read"
    DATA_EXPORT = "data:export"


_READ = {
    P.ORG_READ,
    P.MEMBERS_READ,
    P.SERVICES_READ,
    P.TELEMETRY_READ,
    P.ALERTS_READ,
    P.INCIDENTS_READ,
    P.RUNBOOKS_READ,
    P.EVALUATION_READ,
}
_ENGINEER = _READ | {
    P.DEPLOYMENTS_WRITE,
    P.ALERTS_MANAGE,
    P.INCIDENTS_WRITE,
    P.AI_INVOKE,
    P.ACTIONS_PROPOSE,
    P.ACTIONS_RUN_DIAGNOSTIC,
    P.POSTMORTEMS_WRITE,
    P.RUNBOOKS_WRITE,
}
_SRE = _ENGINEER | {
    P.SERVICES_WRITE,
    P.ALERT_RULES_WRITE,
    P.INCIDENTS_COMMAND,
    P.ACTIONS_APPROVE,
    P.EVALUATION_RUN,
}
_COMMANDER = _ENGINEER | {
    P.ALERT_RULES_WRITE,
    P.INCIDENTS_COMMAND,
    P.ACTIONS_APPROVE,
    P.POSTMORTEMS_APPROVE,
    P.USAGE_READ,
}
_ADMIN: set[P] = {p for p in P if p is not P.ORG_DELETE}

ROLE_PERMISSIONS: dict[Role, frozenset[P]] = {
    Role.OWNER: frozenset(P),
    Role.ADMIN: frozenset(_ADMIN),
    Role.INCIDENT_COMMANDER: frozenset(_COMMANDER),
    Role.SRE_ENGINEER: frozenset(_SRE),
    Role.ENGINEER: frozenset(_ENGINEER),
    Role.OBSERVER: frozenset(_READ),
}


def has_permission(role: Role | str, permission: P | str) -> bool:
    return P(permission) in ROLE_PERMISSIONS[Role(role)]


def permissions_for(role: Role | str) -> list[str]:
    return sorted(p.value for p in ROLE_PERMISSIONS[Role(role)])
