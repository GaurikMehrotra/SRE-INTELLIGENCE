/** Mirrors backend app/core/rbac.py P. The server is authoritative; the UI only hides what would be refused. */
export const P = {
  ORG_READ: "org:read",
  ORG_UPDATE: "org:update",
  ORG_DELETE: "org:delete",
  MEMBERS_READ: "members:read",
  MEMBERS_MANAGE: "members:manage",
  TEAMS_MANAGE: "teams:manage",
  SERVICES_READ: "services:read",
  SERVICES_WRITE: "services:write",
  TELEMETRY_READ: "telemetry:read",
  DEPLOYMENTS_WRITE: "deployments:write",
  ALERTS_READ: "alerts:read",
  ALERTS_MANAGE: "alerts:manage",
  ALERT_RULES_WRITE: "alert_rules:write",
  INCIDENTS_READ: "incidents:read",
  INCIDENTS_WRITE: "incidents:write",
  INCIDENTS_COMMAND: "incidents:command",
  AI_INVOKE: "ai:invoke",
  ACTIONS_PROPOSE: "actions:propose",
  ACTIONS_RUN_DIAGNOSTIC: "actions:run_diagnostic",
  ACTIONS_APPROVE: "actions:approve",
  POSTMORTEMS_WRITE: "postmortems:write",
  POSTMORTEMS_APPROVE: "postmortems:approve",
  RUNBOOKS_READ: "runbooks:read",
  RUNBOOKS_WRITE: "runbooks:write",
  EVALUATION_READ: "evaluation:read",
  EVALUATION_RUN: "evaluation:run",
  AUDIT_READ: "audit:read",
  INTEGRATIONS_MANAGE: "integrations:manage",
  API_KEYS_MANAGE: "api_keys:manage",
  USAGE_READ: "usage:read",
  DATA_EXPORT: "data:export",
} as const;

export type Permission = (typeof P)[keyof typeof P];

export const ROLES = [
  { value: "owner", label: "Owner" },
  { value: "admin", label: "Administrator" },
  { value: "incident_commander", label: "Incident Commander" },
  { value: "sre_engineer", label: "SRE Engineer" },
  { value: "engineer", label: "Engineer" },
  { value: "observer", label: "Observer" },
] as const;

export type RoleValue = (typeof ROLES)[number]["value"];

export const SEVERITIES = ["SEV-1", "SEV-2", "SEV-3", "SEV-4"] as const;
export type Severity = (typeof SEVERITIES)[number];
