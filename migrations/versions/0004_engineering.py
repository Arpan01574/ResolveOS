"""Scoped investigations, immutable attempts and protected execution receipts."""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE engineering_investigations (
    run_id UUID NOT NULL,
    repository VARCHAR NOT NULL,
    baseline VARCHAR NOT NULL,
    profile VARCHAR NOT NULL,
    objective JSONB NOT NULL,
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
    UNIQUE (run_id)
)""")
    op.execute("""CREATE TABLE engineering_attempts (
    number INTEGER NOT NULL,
    workspace UUID NOT NULL,
    candidate VARCHAR NOT NULL,
    patch VARCHAR NOT NULL,
    diff VARCHAR NOT NULL,
    proposal JSONB NOT NULL,
    investigation_id UUID NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, investigation_id) REFERENCES engineering_investigations (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, id) REFERENCES agent_actions (organization_id, issue_id, id),
    UNIQUE (investigation_id, number),
    UNIQUE (investigation_id, candidate),
    CHECK (number BETWEEN 1 AND 3),
    UNIQUE (workspace)
)""")
    op.execute("""CREATE TABLE engineering_verifications (
    attempt_id UUID,
    workspace UUID NOT NULL,
    candidate VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    report JSONB NOT NULL,
    investigation_id UUID NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, investigation_id) REFERENCES engineering_investigations (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, attempt_id) REFERENCES engineering_attempts (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, id) REFERENCES agent_actions (organization_id, issue_id, id),
    UNIQUE (investigation_id, workspace)
)""")
    op.execute("""CREATE TABLE engineering_publications (
    attempt_id UUID NOT NULL,
    verification_id UUID NOT NULL,
    interrupt_id UUID NOT NULL,
    binding VARCHAR NOT NULL,
    target JSONB NOT NULL,
    review JSONB NOT NULL,
    status VARCHAR NOT NULL,
    outcome JSONB NOT NULL,
    investigation_id UUID NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, investigation_id) REFERENCES engineering_investigations (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, attempt_id) REFERENCES engineering_attempts (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, verification_id) REFERENCES engineering_verifications (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, interrupt_id) REFERENCES agent_interrupts (organization_id, issue_id, id),
    UNIQUE (attempt_id),
    UNIQUE (interrupt_id),
    UNIQUE (binding)
)""")
    op.execute("""DO $body$ BEGIN
    IF current_user='resolveos_owner' AND EXISTS (SELECT FROM pg_roles WHERE rolname='resolveos_app') THEN
        GRANT SELECT,INSERT ON engineering_investigations,engineering_attempts,engineering_verifications,engineering_publications TO resolveos_app;
        GRANT UPDATE(status,outcome) ON engineering_publications TO resolveos_app;
    END IF;
    END $body$;""")


def downgrade() -> None:
    op.execute("""DO $body$ BEGIN
        IF EXISTS (SELECT FROM engineering_investigations) THEN
            RAISE EXCEPTION 'Refusing to discard engineering investigations';
        END IF;
    END $body$;""")
    for name in ("publications", "verifications", "attempts", "investigations"):
        op.drop_table("engineering_" + name)
