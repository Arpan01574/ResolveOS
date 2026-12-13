"""Worker observations, schema probe and restricted lifecycle projection."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_ORIGINAL = """CREATE OR REPLACE FUNCTION public.flow_apply() RETURNS trigger LANGUAGE plpgsql
        SECURITY DEFINER SET search_path = pg_catalog AS $$
        BEGIN
          IF NEW.before <> NEW.after THEN
              UPDATE public.issues SET status=NEW.after,updated_at=clock_timestamp()
              WHERE organization_id=NEW.organization_id AND id=NEW.issue_id
                AND status=NEW.before AND version=NEW.version;
              IF NOT FOUND THEN RAISE EXCEPTION 'stale issue event'; END IF;
          END IF;
          RETURN NEW;
        END $$"""

_RULES = """
          IF NEW.before <> NEW.after THEN
            IF NOT EXISTS (
              SELECT 1 FROM public.flow_cases c
                JOIN public.memberships m ON m.organization_id=c.organization_id
                JOIN public.users u ON u.id=m.user_id
                JOIN public.organizations o ON o.id=m.organization_id
              WHERE c.issue_id=NEW.issue_id AND c.organization_id=NEW.organization_id
                AND c.cycle=NEW.cycle AND c.sequence=NEW.sequence AND m.user_id=NEW.actor_id
                AND m.is_active AND u.is_active AND o.is_active
                AND (NEW.after NOT IN ('CLOSED','CANCELLED') OR m.role='ADMIN')
            ) OR NEW.before='CANCELLED'
              OR (NEW.before='CLOSED') <> (NEW.after='REOPENED')
              OR (NEW.before='ESCALATED' AND NEW.after NOT IN ('INVESTIGATING','CANCELLED'))
            THEN RAISE EXCEPTION 'invalid flow transition'; END IF;

            IF NEW.after='CLOSED' AND (NEW.before<>'VALIDATING' OR NEW.kind<>'CLOSURE'
              OR NEW.job_id IS NOT NULL OR NOT EXISTS (
                SELECT 1 FROM public.flow_targets t
                 JOIN public.flow_deliveries d ON d.target_id=t.id
                 JOIN public.flow_validations v ON v.delivery_id=d.id
                 JOIN public.flow_responses r ON r.validation_id=v.id
                 JOIN public.issues i ON i.id=t.issue_id AND i.reported_by=r.actor_id
                WHERE t.organization_id=NEW.organization_id AND t.issue_id=NEW.issue_id
                  AND t.cycle=NEW.cycle AND t.id::text=NEW.detail->>'target'
                  AND d.id::text=NEW.detail->>'delivery' AND v.id::text=NEW.detail->>'request'
                  AND v.outcome='PASSED' AND r.outcome='RESOLVED'
                  AND NOT EXISTS (SELECT 1 FROM public.flow_targets n WHERE n.issue_id=t.issue_id
                     AND n.cycle=t.cycle AND n.number>t.number)
              )) THEN RAISE EXCEPTION 'missing closure evidence'; END IF;
          END IF;
"""


def upgrade() -> None:
    op.execute("""CREATE TABLE worker_pulses(
      id uuid PRIMARY KEY, organization_id uuid NOT NULL REFERENCES organizations(id),
      profile varchar NOT NULL, beat timestamptz NOT NULL, deadline timestamptz NOT NULL,
      running boolean NOT NULL, active integer NOT NULL CHECK(active BETWEEN 0 AND 8),
      failures integer NOT NULL CHECK(failures>=0))""")
    op.create_index("ix_worker_pulses_org", "worker_pulses", ["organization_id", "beat"])
    op.execute(_ORIGINAL.replace("BEGIN", "BEGIN" + _RULES))
    op.execute("""DO $$ BEGIN
      IF current_user='resolveos_owner' AND EXISTS(SELECT FROM pg_roles WHERE rolname='resolveos_app') THEN
        GRANT SELECT,INSERT,UPDATE(beat,deadline,running,active,failures) ON worker_pulses TO resolveos_app;
        IF to_regclass('public.alembic_version') IS NOT NULL THEN
          GRANT SELECT ON public.alembic_version TO resolveos_app;
        END IF;
      END IF;
    END $$""")


def downgrade() -> None:
    op.execute("""DO $$ BEGIN
      IF current_user='resolveos_owner' AND EXISTS(SELECT FROM pg_roles WHERE rolname='resolveos_app') THEN
        REVOKE SELECT ON public.alembic_version FROM resolveos_app;
      END IF;
    END $$""")
    op.execute(_ORIGINAL)
    op.drop_table("worker_pulses")
