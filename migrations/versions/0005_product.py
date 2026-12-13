"""Append-only product discovery, governance and engineering plans."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE product_mandates (
    reviewer UUID,
    generation INTEGER NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, reviewer) REFERENCES memberships (organization_id, user_id),
    UNIQUE (issue_id, generation)
)""")
    op.execute("""CREATE TABLE product_investigations (
    run_id UUID NOT NULL,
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
    UNIQUE (organization_id, issue_id)
)""")
    op.execute("""CREATE TABLE product_revisions (
    product_id UUID NOT NULL,
    run_id UUID NOT NULL,
    parent_id UUID,
    number INTEGER NOT NULL,
    digest VARCHAR NOT NULL,
    document JSONB NOT NULL,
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
    FOREIGN KEY(organization_id, issue_id, product_id) REFERENCES product_investigations (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, run_id) REFERENCES agent_runs (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, parent_id) REFERENCES product_revisions (organization_id, issue_id, id),
    UNIQUE (issue_id, number),
    CHECK (digest ~ '^[0-9a-f]{64}$'),
    CHECK (number between 1 and 100 and jsonb_typeof(document) = 'object')
)""")
    op.execute("""CREATE TABLE product_resolutions (
    conflict_id UUID NOT NULL,
    mandate_id UUID NOT NULL,
    selected UUID NOT NULL,
    reason VARCHAR NOT NULL,
    revision_id UUID NOT NULL,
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
    FOREIGN KEY(organization_id, issue_id, conflict_id) REFERENCES memory_conflicts (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, selected) REFERENCES memory_records (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, mandate_id) REFERENCES product_mandates (organization_id, issue_id, id),
    UNIQUE (conflict_id)
)""")
    op.execute("""CREATE TABLE product_reviews (
    mandate_id UUID NOT NULL,
    interrupt_id UUID NOT NULL,
    digest VARCHAR NOT NULL,
    revision_id UUID NOT NULL,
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
    FOREIGN KEY(organization_id, issue_id, mandate_id) REFERENCES product_mandates (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, interrupt_id) REFERENCES agent_interrupts (organization_id, issue_id, id),
    UNIQUE (interrupt_id),
    CHECK (digest ~ '^[0-9a-f]{64}$')
)""")
    op.execute("""CREATE TABLE product_decisions (
    review_id UUID NOT NULL,
    choice VARCHAR NOT NULL,
    role VARCHAR NOT NULL,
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
    FOREIGN KEY(organization_id, issue_id, review_id) REFERENCES product_reviews (organization_id, issue_id, id),
    UNIQUE (review_id),
    CHECK (choice IN ('APPROVE','REJECT','REQUEST_CHANGES','REQUEST_INFORMATION'))
)""")
    op.execute("""CREATE TABLE product_plans (
    decision_id UUID NOT NULL,
    digest VARCHAR NOT NULL,
    proposal JSONB NOT NULL,
    revision_id UUID NOT NULL,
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
    FOREIGN KEY(organization_id, issue_id, decision_id) REFERENCES product_decisions (organization_id, issue_id, id),
    UNIQUE (revision_id, digest),
    CHECK (digest ~ '^[0-9a-f]{64}$')
)""")
    op.execute("""CREATE TABLE engineering_tickets (
    plan_id UUID NOT NULL,
    key VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    revision_id UUID NOT NULL,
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
    UNIQUE (revision_id, key),
    UNIQUE (organization_id, issue_id, plan_id, id),
    CHECK (status='OPEN')
)""")
    op.execute("""CREATE TABLE engineering_ticket_dependencies (
    plan_id UUID NOT NULL,
    ticket_id UUID NOT NULL,
    requires_id UUID NOT NULL,
    issue_id UUID NOT NULL,
    organization_id UUID NOT NULL,
    actor_id UUID NOT NULL,
    id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT clock_timestamp() NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY(organization_id, issue_id) REFERENCES issues (organization_id, id),
    FOREIGN KEY(organization_id, actor_id) REFERENCES memberships (organization_id, user_id),
    UNIQUE (organization_id, issue_id, id),
    FOREIGN KEY(organization_id, issue_id, plan_id, ticket_id) REFERENCES engineering_tickets (organization_id, issue_id, plan_id, id),
    FOREIGN KEY(organization_id, issue_id, plan_id, requires_id) REFERENCES engineering_tickets (organization_id, issue_id, plan_id, id),
    UNIQUE (ticket_id, requires_id),
    CHECK (ticket_id<>requires_id)
)""")
    op.execute("""DO $body$ BEGIN
        IF current_user='resolveos_owner' AND EXISTS (SELECT FROM pg_roles WHERE rolname='resolveos_app') THEN
            GRANT SELECT,INSERT ON product_mandates,product_investigations,product_revisions,product_resolutions,product_reviews,product_decisions,product_plans,engineering_tickets,engineering_ticket_dependencies TO resolveos_app;
        END IF;
    END $body$;""")


def downgrade() -> None:
    op.execute("""DO $body$ BEGIN
        IF EXISTS (SELECT FROM product_investigations) OR EXISTS (SELECT FROM product_mandates) THEN
            RAISE EXCEPTION 'Refusing to discard product history';
        END IF;
    END $body$;""")
    op.drop_table("engineering_ticket_dependencies")
    op.drop_table("engineering_tickets")
    op.drop_table("product_plans")
    op.drop_table("product_decisions")
    op.drop_table("product_reviews")
    op.drop_table("product_resolutions")
    op.drop_table("product_revisions")
    op.drop_table("product_investigations")
    op.drop_table("product_mandates")
