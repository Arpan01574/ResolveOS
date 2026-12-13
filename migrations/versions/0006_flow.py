"""Issue events, durable leases, engineering projections and resolution evidence."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("issue_state", "issues")
    op.create_check_constraint(
        "issue_state",
        "issues",
        "version>0 AND status IN ('NEW','INVESTIGATING','WAITING_FOR_INPUT','AWAITING_APPROVAL','PROPOSED_RESOLUTION','IN_PROGRESS','BLOCKED','DELIVERED','VALIDATING','CLOSED','REOPENED','ESCALATED','CANCELLED') AND classification IN ('UNKNOWN','BUG','ENHANCEMENT','NEW_FEATURE','CONFIGURATION_OR_OPERATIONAL','DUPLICATE')",
    )
    op.execute("""CREATE TABLE flow_cases (
    owner UUID,
    sequence INTEGER NOT NULL,
    cycle INTEGER NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, owner) REFERENCES memberships (organization_id, user_id),
    UNIQUE (issue_id),
    CHECK (cycle>0 AND sequence>=0)
)""")
    op.execute("""CREATE TABLE flow_links (
    related UUID NOT NULL,
    kind VARCHAR NOT NULL,
    reason VARCHAR NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, related) REFERENCES issues (organization_id, id),
    CHECK (issue_id<>related AND kind IN ('POTENTIAL','DUPLICATE','RELATED','RECURRENCE','DISTINCT')),
    UNIQUE (issue_id, related, kind)
)""")
    op.execute(
        """CREATE UNIQUE INDEX ix_flow_canonical ON flow_links (issue_id) WHERE kind='DUPLICATE'"""
    )
    op.execute("""CREATE TABLE flow_notices (
    recipient UUID NOT NULL,
    key VARCHAR NOT NULL,
    category VARCHAR NOT NULL,
    message VARCHAR NOT NULL,
    read_at TIMESTAMP WITH TIME ZONE,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, recipient) REFERENCES memberships (organization_id, user_id),
    UNIQUE (issue_id, recipient, key)
)""")
    op.execute(
        """CREATE INDEX ix_flow_inbox ON flow_notices (organization_id, recipient, created_at)"""
    )
    op.execute("""CREATE TABLE flow_targets (
    cycle INTEGER NOT NULL,
    version INTEGER NOT NULL,
    number INTEGER NOT NULL,
    report UUID NOT NULL,
    kind VARCHAR NOT NULL,
    definition JSONB NOT NULL,
    revision_id UUID,
    plan_id UUID,
    verification_id UUID,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, revision_id) REFERENCES product_revisions (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, plan_id) REFERENCES product_plans (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, verification_id) REFERENCES engineering_verifications (organization_id, issue_id, id),
    UNIQUE (issue_id, number),
    CHECK (kind IN ('OPERATIONAL','PRODUCT','REPAIR','DUPLICATE'))
)""")
    op.execute("""CREATE TABLE flow_blockers (
    key VARCHAR NOT NULL,
    category VARCHAR NOT NULL,
    ticket_id UUID,
    reason VARCHAR NOT NULL,
    responsible UUID,
    resolved TIMESTAMP WITH TIME ZONE,
    resolution VARCHAR,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, responsible) REFERENCES memberships (organization_id, user_id),
    FOREIGN KEY(organization_id, issue_id, ticket_id) REFERENCES engineering_tickets (organization_id, issue_id, id)
)""")
    op.execute(
        """CREATE UNIQUE INDEX ix_flow_active_block ON flow_blockers (organization_id, issue_id, key) WHERE resolved IS NULL"""
    )
    op.execute("""CREATE TABLE flow_tickets (
    ticket_id UUID NOT NULL,
    owner UUID,
    state VARCHAR NOT NULL,
    version INTEGER NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, ticket_id) REFERENCES engineering_tickets (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, owner) REFERENCES memberships (organization_id, user_id),
    UNIQUE (ticket_id),
    CHECK (version>0 AND state IN ('OPEN','READY','IN_PROGRESS','IN_REVIEW','DONE','CANCELLED','SUPERSEDED'))
)""")
    op.execute("""CREATE TABLE flow_jobs (
    kind VARCHAR NOT NULL,
    key VARCHAR NOT NULL,
    priority INTEGER NOT NULL,
    due TIMESTAMP WITH TIME ZONE NOT NULL,
    state VARCHAR NOT NULL,
    cycle INTEGER NOT NULL,
    max_attempts INTEGER NOT NULL,
    generation INTEGER NOT NULL,
    worker VARCHAR,
    heartbeat TIMESTAMP WITH TIME ZONE,
    expires TIMESTAMP WITH TIME ZONE,
    error VARCHAR,
    run_id UUID,
    interrupt_id UUID,
    blocker_id UUID,
    ordinal INTEGER NOT NULL,
    campaign VARCHAR,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, run_id) REFERENCES agent_runs (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, interrupt_id) REFERENCES agent_interrupts (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, blocker_id) REFERENCES flow_blockers (organization_id, issue_id, id),
    UNIQUE (issue_id, key),
    CHECK (kind IN ('TRACK','REMIND','RESUME','POLL') AND state IN ('PENDING','RUNNING','RETRY','SUCCEEDED','DEAD_LETTER','CANCELLED','PAUSED')),
    CHECK (max_attempts BETWEEN 1 AND 10 AND generation BETWEEN 0 AND max_attempts AND ordinal BETWEEN 0 AND 10),
    CHECK ((state='RUNNING')=(expires IS NOT NULL AND worker IS NOT NULL)),
    CHECK ((kind='REMIND')=(blocker_id IS NOT NULL) AND (kind IN ('RESUME','POLL'))=(run_id IS NOT NULL))
)""")
    op.execute("""CREATE INDEX ix_flow_due ON flow_jobs (organization_id, state, due, priority)""")
    op.execute(
        """CREATE INDEX ix_flow_expired ON flow_jobs (organization_id, expires) WHERE state='RUNNING'"""
    )
    op.execute("""CREATE TABLE flow_attempts (
    job_id UUID NOT NULL,
    generation INTEGER NOT NULL,
    worker VARCHAR NOT NULL,
    outcome VARCHAR NOT NULL,
    error VARCHAR,
    delay_ms INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, job_id) REFERENCES flow_jobs (organization_id, issue_id, id),
    UNIQUE (job_id, generation, outcome)
)""")
    op.execute("""CREATE TABLE flow_events (
    sequence INTEGER NOT NULL,
    cycle INTEGER NOT NULL,
    version INTEGER NOT NULL,
    kind VARCHAR NOT NULL,
    before VARCHAR NOT NULL,
    after VARCHAR NOT NULL,
    reason VARCHAR NOT NULL,
    detail JSONB NOT NULL,
    job_id UUID,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, job_id) REFERENCES flow_jobs (organization_id, issue_id, id),
    UNIQUE (issue_id, sequence)
)""")
    op.execute("""CREATE TABLE flow_deliveries (
    target_id UUID NOT NULL,
    environment VARCHAR NOT NULL,
    artifact VARCHAR NOT NULL,
    proof UUID NOT NULL,
    binding VARCHAR NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, target_id) REFERENCES flow_targets (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, proof) REFERENCES flow_events (organization_id, issue_id, id),
    UNIQUE (target_id),
    UNIQUE (binding)
)""")
    op.execute("""CREATE TABLE flow_validations (
    delivery_id UUID NOT NULL,
    outcome VARCHAR NOT NULL,
    data JSONB NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, delivery_id) REFERENCES flow_deliveries (organization_id, issue_id, id),
    UNIQUE (delivery_id)
)""")
    op.execute("""CREATE TABLE flow_responses (
    validation_id UUID NOT NULL,
    outcome VARCHAR NOT NULL,
    reason VARCHAR NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, validation_id) REFERENCES flow_validations (organization_id, issue_id, id),
    UNIQUE (validation_id)
)""")
    # Only append-only lifecycle events can project status. Runtime cannot UPDATE issues.status.
    op.execute("""CREATE FUNCTION public.flow_apply() RETURNS trigger LANGUAGE plpgsql
        SECURITY DEFINER SET search_path = pg_catalog AS $$
        BEGIN
          IF NEW.before <> NEW.after THEN
              UPDATE public.issues SET status=NEW.after,updated_at=clock_timestamp()
              WHERE organization_id=NEW.organization_id AND id=NEW.issue_id
                AND status=NEW.before AND version=NEW.version;
              IF NOT FOUND THEN RAISE EXCEPTION 'stale issue event'; END IF;
          END IF;
          RETURN NEW;
        END $$""")
    op.execute("REVOKE ALL ON FUNCTION public.flow_apply() FROM PUBLIC")
    op.execute("""CREATE TRIGGER flow_apply AFTER INSERT ON flow_events
      FOR EACH ROW EXECUTE FUNCTION public.flow_apply()""")
    op.execute("""DO $body$ BEGIN
        IF current_user='resolveos_owner' AND EXISTS (SELECT FROM pg_roles WHERE rolname='resolveos_app') THEN
            GRANT SELECT,INSERT ON flow_cases,flow_links,flow_notices,flow_targets,flow_blockers,flow_tickets,flow_jobs,flow_attempts,flow_events,flow_deliveries,flow_validations,flow_responses TO resolveos_app;
            GRANT UPDATE(owner,sequence,cycle) ON flow_cases TO resolveos_app;
            GRANT UPDATE(owner,state,version) ON flow_tickets TO resolveos_app;
            GRANT UPDATE(resolved,resolution) ON flow_blockers TO resolveos_app;
            GRANT UPDATE(read_at) ON flow_notices TO resolveos_app;
            GRANT UPDATE(state,worker,due,error,generation,heartbeat,expires) ON flow_jobs TO resolveos_app;
        END IF;
    END $body$;""")


def downgrade() -> None:
    op.execute("""DO $body$ BEGIN
        IF EXISTS (SELECT FROM flow_cases) OR EXISTS (SELECT FROM flow_jobs) OR EXISTS (SELECT FROM issues WHERE status<>'NEW') THEN
            RAISE EXCEPTION 'Refusing to discard ownership history';
        END IF;
    END $body$;""")
    op.execute("DROP TRIGGER flow_apply ON flow_events")
    op.execute("DROP FUNCTION public.flow_apply()")
    op.drop_table("flow_responses")
    op.drop_table("flow_validations")
    op.drop_table("flow_deliveries")
    op.drop_table("flow_events")
    op.drop_table("flow_attempts")
    op.drop_table("flow_jobs")
    op.drop_table("flow_tickets")
    op.drop_table("flow_blockers")
    op.drop_table("flow_targets")
    op.drop_table("flow_notices")
    op.drop_table("flow_links")
    op.drop_table("flow_cases")
    op.drop_constraint("issue_state", "issues")
    op.create_check_constraint(
        "issue_state",
        "issues",
        "version>0 AND status='NEW' AND classification IN ('UNKNOWN','BUG','ENHANCEMENT','NEW_FEATURE','CONFIGURATION_OR_OPERATIONAL','DUPLICATE')",
    )
