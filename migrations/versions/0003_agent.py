"""agent"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_runs",
        sa.Column("thread", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("objective", sa.String(), nullable=False),
        sa.Column("capabilities", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("limits", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("spend", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("plan", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("disposition", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("conclusion", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("waiting_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checkpoint", sa.String(), nullable=True),
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('CREATED','RUNNING','WAITING_FOR_INPUT','WAITING_FOR_REVIEW','COMPLETED','HANDOFF_REQUIRED','ESCALATED','BUDGET_EXHAUSTED','FAILED','CANCELLED')"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "issue_id", "id"),
        sa.UniqueConstraint("thread"),
    )
    op.create_index(
        "one_active_investigation",
        "agent_runs",
        ["organization_id", "issue_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('CREATED','RUNNING','WAITING_FOR_INPUT','WAITING_FOR_REVIEW')"
        ),
    )
    op.create_table(
        "agent_actions",
        sa.Column("step", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("source_version", sa.Integer(), nullable=False),
        sa.Column("memory_version", sa.Integer(), nullable=False),
        sa.Column("decision", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("usage", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("observation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=True),
        sa.Column("finished", sa.DateTime(timezone=True), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "step>0 AND status IN ('RESERVED','PROPOSED','RUNNING','REJECTED','SUCCEEDED','FAILED','TIMED_OUT','INFRASTRUCTURE_ERROR','UNKNOWN_OUTCOME','CANCELLED')"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "run_id"],
            ["agent_runs.organization_id", "agent_runs.issue_id", "agent_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "issue_id", "id"),
        sa.UniqueConstraint("run_id", "step"),
    )
    op.create_table(
        "agent_events",
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "run_id"],
            ["agent_runs.organization_id", "agent_runs.issue_id", "agent_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "issue_id", "id"),
        sa.UniqueConstraint("run_id", "sequence"),
    )
    op.create_table(
        "agent_interrupts",
        sa.Column("action_id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=True),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("prompt", sa.String(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("binding", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("memory_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("reply_id", sa.Uuid(), nullable=True),
        sa.Column("responded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("issue_id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','ANSWER','PARTIAL','APPROVE','DENY','CANCELLED','STALE')"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "action_id"],
            ["agent_actions.organization_id", "agent_actions.issue_id", "agent_actions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "question_id"],
            ["memory_records.organization_id", "memory_records.issue_id", "memory_records.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "run_id"],
            ["agent_runs.organization_id", "agent_runs.issue_id", "agent_runs.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("action_id"),
        sa.UniqueConstraint("organization_id", "issue_id", "id"),
    )
    op.create_index(
        "one_pending",
        "agent_interrupts",
        ["run_id"],
        unique=True,
        postgresql_where=sa.text("status='PENDING'"),
    )

    op.drop_constraint("issue_state", "issues")
    op.create_check_constraint(
        "issue_state",
        "issues",
        "version>0 AND status='NEW' AND classification IN ('UNKNOWN','BUG','ENHANCEMENT','NEW_FEATURE','CONFIGURATION_OR_OPERATIONAL','DUPLICATE')",
    )
    # Freeze the 3.3.0 PostgresSaver layout (versions 0..9). All tables are new,
    # so regular index creation is safe inside the migration transaction.
    op.execute("CREATE SCHEMA resolve_graph")
    op.execute("CREATE TABLE resolve_graph.checkpoint_migrations (v integer PRIMARY KEY)")
    op.execute("INSERT INTO resolve_graph.checkpoint_migrations SELECT generate_series(0,9)")
    op.execute("""CREATE TABLE resolve_graph.checkpoints(
        thread_id text NOT NULL, checkpoint_ns text NOT NULL DEFAULT '', checkpoint_id text NOT NULL,
        parent_checkpoint_id text, type text, checkpoint jsonb NOT NULL, metadata jsonb NOT NULL DEFAULT '{}',
        PRIMARY KEY(thread_id,checkpoint_ns,checkpoint_id))""")
    op.execute("""CREATE TABLE resolve_graph.checkpoint_blobs(
        thread_id text NOT NULL, checkpoint_ns text NOT NULL DEFAULT '', channel text NOT NULL,
        version text NOT NULL,type text NOT NULL, blob bytea, PRIMARY KEY(thread_id,checkpoint_ns,channel,version))""")
    op.execute("""CREATE TABLE resolve_graph.checkpoint_writes(
        thread_id text NOT NULL, checkpoint_ns text NOT NULL DEFAULT '', checkpoint_id text NOT NULL,
        task_id text NOT NULL,idx integer NOT NULL, channel text NOT NULL, type text, blob bytea NOT NULL,
        task_path text NOT NULL DEFAULT '', PRIMARY KEY(thread_id,checkpoint_ns,checkpoint_id,task_id,idx))""")
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
        op.execute(f"CREATE INDEX {table}_thread_id_idx ON resolve_graph.{table}(thread_id)")
    op.execute("""DO $body$ BEGIN
    IF current_user='resolveos_owner' AND EXISTS (SELECT FROM pg_roles WHERE rolname='resolveos_app') THEN
        GRANT USAGE ON SCHEMA resolve_graph TO resolveos_app;
        GRANT SELECT, INSERT ON resolve_graph.checkpoints,resolve_graph.checkpoint_blobs,resolve_graph.checkpoint_writes TO resolveos_app;
        GRANT UPDATE (checkpoint,metadata) ON resolve_graph.checkpoints TO resolveos_app;
        GRANT UPDATE (channel,type,blob) ON resolve_graph.checkpoint_writes TO resolveos_app;
        GRANT SELECT,INSERT ON agent_runs,agent_actions,agent_events,agent_interrupts TO resolveos_app;
        GRANT UPDATE (status,spend,plan,disposition,conclusion,deadline,waiting_since,checkpoint) ON agent_runs TO resolveos_app;
        GRANT UPDATE (status,decision,usage,observation,fingerprint,finished) ON agent_actions TO resolveos_app;
        GRANT UPDATE (status,reply_id,responded_at) ON agent_interrupts TO resolveos_app;
        GRANT UPDATE (classification) ON issues TO resolveos_app;
    END IF;
    END $body$;""")


def downgrade() -> None:
    op.drop_constraint("issue_state", "issues")
    # Refuse downgrade with committed classifications rather than discarding them.
    op.create_check_constraint(
        "issue_state", "issues", "version>0 AND status='NEW' AND classification='UNKNOWN'"
    )
    op.execute("""DO $body$ BEGIN
    IF current_user='resolveos_owner' AND EXISTS (SELECT FROM pg_roles WHERE rolname='resolveos_app') THEN
        REVOKE UPDATE (classification) ON issues FROM resolveos_app;
    END IF;
    END $body$;""")
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"):
        op.drop_table(table, schema="resolve_graph")
    op.execute("DROP SCHEMA resolve_graph")
    op.drop_index(
        "one_pending", table_name="agent_interrupts", postgresql_where=sa.text("status='PENDING'")
    )
    op.drop_table("agent_interrupts")
    op.drop_table("agent_events")
    op.drop_table("agent_actions")
    op.drop_index(
        "one_active_investigation",
        table_name="agent_runs",
        postgresql_where=sa.text(
            "status IN ('CREATED','RUNNING','WAITING_FOR_INPUT','WAITING_FOR_REVIEW')"
        ),
    )
    op.drop_table("agent_runs")
