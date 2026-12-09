"""Row-level security for tenant tables, application role grants and feature flag defaults.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-09
"""

from collections.abc import Sequence

from alembic import op
from app.core.config import get_settings

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# audit_events additionally accepts inserts of user-level events (org_id IS NULL); reading them needs bypass.
# Snapshot of tenant tables at this revision (new tenant tables must add their own policy in later revisions).
TENANT_TABLES = [
    "action_requests",
    "ai_analyses",
    "ai_requests",
    "alert_rule_states",
    "alert_rules",
    "alerts",
    "api_keys",
    "audit_events",
    "correlation_runs",
    "data_exports",
    "dependency_changes",
    "deployments",
    "evaluation_results",
    "evaluation_runs",
    "follow_up_tasks",
    "incident_events",
    "incident_evidence",
    "incident_links",
    "incident_notes",
    "incident_runbooks",
    "incident_services",
    "incidents",
    "integrations",
    "notifications",
    "org_counters",
    "org_feature_flags",
    "org_quotas",
    "postmortem_reviews",
    "postmortems",
    "retention_policies",
    "runbook_services",
    "runbook_versions",
    "runbooks",
    "service_dependencies",
    "service_health_snapshots",
    "services",
    "team_members",
    "teams",
]

POLICY = (
    "org_id = NULLIF(current_setting('app.org_id', true), '')::uuid "
    "OR current_setting('app.bypass_rls', true) = 'on'"
)

FEATURE_FLAGS = [
    ("ai_assistant", "AI investigation assistant", True),
    ("sandbox_remediation", "Allow sandbox (non-simulated) remediation against is_sandbox services", True),
    ("evaluation", "Evaluation harness", True),
    ("auto_correlation", "Run correlation automatically when an incident is created", True),
    ("ai_postmortem_draft", "Allow AI enrichment of postmortem drafts", True),
    ("dependency_discovery", "Trace-derived dependency discovery", True),
]


def upgrade() -> None:
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        check = f"org_id IS NULL OR {POLICY}" if table == "audit_events" else POLICY
        op.execute(f"CREATE POLICY tenant_isolation ON {table} USING ({POLICY}) WITH CHECK ({check})")

    role = get_settings().db_app_role
    op.execute(
        f"""
        DO $$
        BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{role}') THEN
            EXECUTE 'GRANT USAGE ON SCHEMA public TO {role}';
            EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}';
            EXECUTE 'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}';
            EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}';
            EXECUTE 'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {role}';
          END IF;
        END $$;
        """
    )
    for key, desc, default in FEATURE_FLAGS:
        op.execute(
            "INSERT INTO feature_flags (key, description, default_enabled) "
            f"VALUES ('{key}', '{desc}', {'true' if default else 'false'}) ON CONFLICT (key) DO NOTHING"
        )


def downgrade() -> None:
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DELETE FROM feature_flags")
