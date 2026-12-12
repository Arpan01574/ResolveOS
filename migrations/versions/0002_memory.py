"""memory"""

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memory_evidence",
        sa.Column(
            "source",
            sa.Enum(
                "message",
                "event",
                "document",
                "api",
                "diagnostic",
                "log",
                "execution",
                name="source",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("reference", sa.String(), nullable=False),
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column("occurred", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scope_note", sa.String(), nullable=False),
        sa.Column("body", sa.String(length=1200), nullable=False),
        sa.Column("outcome", sa.String(), nullable=True),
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
        sa.CheckConstraint("digest ~ '^[0-9a-f]{64}$'"),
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
        sa.UniqueConstraint("organization_id", "issue_id", "source", "reference", "digest"),
    )
    op.create_index(
        "ix_words_evidence",
        "memory_evidence",
        [sa.literal_column("to_tsvector('simple', body)")],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "memory_vectors",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("issue_id", sa.Uuid(), nullable=True),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("vector", pgvector.sqlalchemy.vector.VECTOR(dim=384), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint("digest ~ '^[0-9a-f]{64}$'"),
        sa.CheckConstraint("(vector IS NULL) <> (error IS NULL)"),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "source", "source_id", "model"),
    )
    op.create_index(
        "ix_vectors_scope", "memory_vectors", ["organization_id", "issue_id", "model"], unique=False
    )
    op.create_table(
        "memory_records",
        sa.Column(
            "kind",
            sa.Enum(
                "claim",
                "requirement",
                "fact",
                "objective",
                "question",
                "hypothesis",
                "constraint",
                "reflection",
                "summary",
                "failed_attempt",
                "observation",
                "decision",
                "candidate",
                name="kind",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("body", sa.String(length=1200), nullable=False),
        sa.Column(
            "state",
            sa.Enum(
                "unverified",
                "verified",
                "corroborated",
                "disputed",
                "superseded",
                "rejected",
                name="state",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("subject", sa.String(), nullable=True),
        sa.Column("attribute", sa.String(), nullable=True),
        sa.Column("value", sa.String(), nullable=True),
        sa.Column("evidence_id", sa.Uuid(), nullable=True),
        sa.Column("answer_id", sa.Uuid(), nullable=True),
        sa.Column("replacement_id", sa.Uuid(), nullable=True),
        sa.Column("pin", sa.String(length=120), nullable=True),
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
        sa.CheckConstraint("length(body)>0"),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "answer_id"],
            ["memory_evidence.organization_id", "memory_evidence.issue_id", "memory_evidence.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "evidence_id"],
            ["memory_evidence.organization_id", "memory_evidence.issue_id", "memory_evidence.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "replacement_id"],
            ["memory_records.organization_id", "memory_records.issue_id", "memory_records.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "issue_id", "id"),
    )
    op.create_index(
        "ix_words_records",
        "memory_records",
        [sa.literal_column("to_tsvector('simple', body)")],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "knowledge_revisions",
        sa.Column("issue_id", sa.Uuid(), nullable=True),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("category", sa.String(), nullable=False),
        sa.Column("origin", sa.String(), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column(
            "approval",
            sa.Enum(
                "approved",
                "draft",
                "disputed",
                "revoked",
                name="approval",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("starts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends", sa.DateTime(timezone=True), nullable=True),
        sa.Column("replaces", sa.Uuid(), nullable=True),
        sa.Column("candidate_id", sa.Uuid(), nullable=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint("digest ~ '^[0-9a-f]{64}$'"),
        sa.CheckConstraint(
            "version>0 AND (ends IS NULL OR starts < ends) AND (candidate_id IS NULL OR issue_id IS NOT NULL)"
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "candidate_id"],
            ["memory_records.organization_id", "memory_records.issue_id", "memory_records.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "replaces"],
            ["knowledge_revisions.organization_id", "knowledge_revisions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("candidate_id"),
        sa.UniqueConstraint("organization_id", "id"),
        sa.UniqueConstraint(
            "organization_id", "issue_id", "key", "version", postgresql_nulls_not_distinct=True
        ),
    )
    op.create_table(
        "memory_conflicts",
        sa.Column("left_id", sa.Uuid(), nullable=False),
        sa.Column("right_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=120), nullable=False),
        sa.Column("resolution", sa.String(), nullable=True),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
        sa.Column("evidence_id", sa.Uuid(), nullable=True),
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
        sa.CheckConstraint("left_id < right_id"),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "evidence_id"],
            ["memory_evidence.organization_id", "memory_evidence.issue_id", "memory_evidence.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "left_id"],
            ["memory_records.organization_id", "memory_records.issue_id", "memory_records.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "right_id"],
            ["memory_records.organization_id", "memory_records.issue_id", "memory_records.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "resolved_by"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "issue_id", "id"),
        sa.UniqueConstraint("organization_id", "issue_id", "left_id", "right_id"),
    )
    op.create_table(
        "knowledge_chunks",
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("heading", sa.String(), nullable=False),
        sa.Column("body", sa.String(), nullable=False),
        sa.Column("digest", sa.String(), nullable=False),
        sa.Column("start", sa.Integer(), nullable=False),
        sa.Column("stop", sa.Integer(), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.CheckConstraint("digest ~ '^[0-9a-f]{64}$'"),
        sa.CheckConstraint("start>=0 AND stop>start AND tokens>0"),
        sa.ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["knowledge_revisions.organization_id", "knowledge_revisions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "document_id", "ordinal"),
    )
    op.create_index(
        "ix_words_chunks",
        "knowledge_chunks",
        [sa.literal_column("to_tsvector('simple', body)")],
        unique=False,
        postgresql_using="gin",
    )
    op.create_table(
        "memory_revisions",
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("operation", sa.String(), nullable=False),
        sa.Column("record_id", sa.Uuid(), nullable=True),
        sa.Column("conflict_id", sa.Uuid(), nullable=True),
        sa.Column("evidence_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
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
        sa.CheckConstraint("version>0"),
        sa.ForeignKeyConstraint(
            ["organization_id", "actor_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "conflict_id"],
            [
                "memory_conflicts.organization_id",
                "memory_conflicts.issue_id",
                "memory_conflicts.id",
            ],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "evidence_id"],
            ["memory_evidence.organization_id", "memory_evidence.issue_id", "memory_evidence.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id", "record_id"],
            ["memory_records.organization_id", "memory_records.issue_id", "memory_records.id"],
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "issue_id"],
            ["issues.organization_id", "issues.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "issue_id", "id"),
        sa.UniqueConstraint("organization_id", "issue_id", "version"),
    )
    op.create_index(
        "ix_words_messages",
        "issue_messages",
        [sa.literal_column("to_tsvector('simple', content)")],
        unique=False,
        postgresql_using="gin",
    )
    op.execute("""
        DO $$ BEGIN
        IF current_user='resolveos_owner' AND EXISTS (
            SELECT FROM pg_roles WHERE rolname='resolveos_app'
        ) THEN
            GRANT SELECT, INSERT ON memory_records, memory_evidence, memory_conflicts,
                memory_revisions, knowledge_revisions, knowledge_chunks, memory_vectors TO resolveos_app;
            GRANT UPDATE (pin, state, answer_id, replacement_id) ON memory_records TO resolveos_app;
            GRANT UPDATE (resolution, resolved_by, evidence_id) ON memory_conflicts TO resolveos_app;
            GRANT UPDATE (digest, vector, error, created_at) ON memory_vectors TO resolveos_app;
        END IF;
        END $$;
    """)


def downgrade() -> None:
    op.drop_index("ix_words_messages", table_name="issue_messages", postgresql_using="gin")
    op.drop_table("memory_revisions")
    op.drop_index("ix_words_chunks", table_name="knowledge_chunks", postgresql_using="gin")
    op.drop_table("knowledge_chunks")
    op.drop_table("memory_conflicts")
    op.drop_table("knowledge_revisions")
    op.drop_index("ix_words_records", table_name="memory_records", postgresql_using="gin")
    op.drop_table("memory_records")
    op.drop_index("ix_vectors_scope", table_name="memory_vectors")
    op.drop_table("memory_vectors")
    op.drop_index("ix_words_evidence", table_name="memory_evidence", postgresql_using="gin")
    op.drop_table("memory_evidence")
