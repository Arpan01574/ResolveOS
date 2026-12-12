"""Tenant and issue keys accompany every private foreign key."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from resolveos.persistence.models import Base as Base
from resolveos.persistence.models import Identity

from .contracts import Approval, Kind, Source, State


class Scoped(Identity):
    organization_id: Mapped[UUID]
    actor_id: Mapped[UUID]


class Private(Scoped):
    issue_id: Mapped[UUID]


def scope(
    *, private: bool = True
) -> tuple[ForeignKeyConstraint, ForeignKeyConstraint, UniqueConstraint]:
    keys = ["organization_id", "issue_id", "id"] if private else ["organization_id", "id"]
    return (
        ForeignKeyConstraint(
            ["organization_id", "issue_id"], ["issues.organization_id", "issues.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "actor_id"], ["memberships.organization_id", "memberships.user_id"]
        ),
        UniqueConstraint(*keys),
    )


def link(field: str, table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", "issue_id", field],
        [table + "." + k for k in ("organization_id", "issue_id", "id")],
    )


def words(table: str, column: str) -> Index:
    return Index(
        "ix_words_" + table, text("to_tsvector('simple', " + column + ")"), postgresql_using="gin"
    )


def enum(cls: type[Any]) -> Enum:
    return Enum(
        cls,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda e: [v.value for v in e],
    )


def checksum() -> CheckConstraint:
    return CheckConstraint("digest ~ '^[0-9a-f]{64}$'")


class Evidence(Private, Base):
    __tablename__ = "memory_evidence"
    source: Mapped[Source] = mapped_column(enum(Source))
    reference: Mapped[str]
    digest: Mapped[str]
    occurred: Mapped[datetime]
    scope_note: Mapped[str]
    body: Mapped[str] = mapped_column(String(1200))
    outcome: Mapped[str | None]
    __table_args__ = (
        *scope(),
        checksum(),
        UniqueConstraint("organization_id", "issue_id", "source", "reference", "digest"),
        words("evidence", "body"),
    )


class Record(Private, Base):
    __tablename__ = "memory_records"
    kind: Mapped[Kind] = mapped_column(enum(Kind))
    body: Mapped[str] = mapped_column(String(1200))
    state: Mapped[State] = mapped_column(enum(State), default=State.UNVERIFIED)
    subject: Mapped[str | None]
    attribute: Mapped[str | None]
    value: Mapped[str | None]
    evidence_id: Mapped[UUID | None]
    answer_id: Mapped[UUID | None]
    replacement_id: Mapped[UUID | None]
    pin: Mapped[str | None] = mapped_column(String(120))
    __table_args__ = (
        *scope(),
        link("evidence_id", "memory_evidence"),
        link("answer_id", "memory_evidence"),
        link("replacement_id", "memory_records"),
        words("records", "body"),
        CheckConstraint("length(body)>0"),
    )


class Conflict(Private, Base):
    __tablename__ = "memory_conflicts"
    left_id: Mapped[UUID]
    right_id: Mapped[UUID]
    reason: Mapped[str] = mapped_column(String(120))
    resolution: Mapped[str | None]
    resolved_by: Mapped[UUID | None]
    evidence_id: Mapped[UUID | None]
    __table_args__ = (
        *scope(),
        link("left_id", "memory_records"),
        link("right_id", "memory_records"),
        link("evidence_id", "memory_evidence"),
        ForeignKeyConstraint(
            ["organization_id", "resolved_by"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        UniqueConstraint("organization_id", "issue_id", "left_id", "right_id"),
        CheckConstraint("left_id < right_id"),
    )


class Revision(Private, Base):
    __tablename__ = "memory_revisions"
    version: Mapped[int]
    operation: Mapped[str]
    record_id: Mapped[UUID | None]
    conflict_id: Mapped[UUID | None]
    evidence_id: Mapped[UUID | None]
    reason: Mapped[str | None]
    __table_args__ = (
        *scope(),
        link("record_id", "memory_records"),
        link("evidence_id", "memory_evidence"),
        link("conflict_id", "memory_conflicts"),
        UniqueConstraint("organization_id", "issue_id", "version"),
        CheckConstraint("version>0"),
    )


class Document(Scoped, Base):
    """Stable identity is (tenant, optional issue, key). Each row is one revision."""

    __tablename__ = "knowledge_revisions"
    issue_id: Mapped[UUID | None]
    key: Mapped[str]
    version: Mapped[int]
    title: Mapped[str]
    category: Mapped[str]
    origin: Mapped[str]
    body: Mapped[str]
    digest: Mapped[str]
    approval: Mapped[Approval] = mapped_column(enum(Approval))
    starts: Mapped[datetime]
    ends: Mapped[datetime | None]
    replaces: Mapped[UUID | None]
    candidate_id: Mapped[UUID | None]
    __table_args__ = (
        *scope(private=False),
        checksum(),
        link("candidate_id", "memory_records"),
        ForeignKeyConstraint(
            ["organization_id", "replaces"],
            ["knowledge_revisions.organization_id", "knowledge_revisions.id"],
        ),
        UniqueConstraint(
            "organization_id", "issue_id", "key", "version", postgresql_nulls_not_distinct=True
        ),
        UniqueConstraint("candidate_id"),
        CheckConstraint(
            "version>0 AND (ends IS NULL OR starts < ends) AND (candidate_id IS NULL OR issue_id IS NOT NULL)"
        ),
    )


class Chunk(Identity, Base):
    __tablename__ = "knowledge_chunks"
    organization_id: Mapped[UUID]
    document_id: Mapped[UUID]
    ordinal: Mapped[int]
    heading: Mapped[str]
    body: Mapped[str]
    digest: Mapped[str]
    start: Mapped[int]
    stop: Mapped[int]
    tokens: Mapped[int]
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["knowledge_revisions.organization_id", "knowledge_revisions.id"],
        ),
        checksum(),
        UniqueConstraint("organization_id", "document_id", "ordinal"),
        words("chunks", "body"),
        CheckConstraint("start>=0 AND stop>start AND tokens>0"),
    )


class Embedding(Identity, Base):
    __tablename__ = "memory_vectors"
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))
    issue_id: Mapped[UUID | None]
    source: Mapped[str]
    source_id: Mapped[UUID]
    digest: Mapped[str]
    model: Mapped[str]
    vector: Mapped[list[float] | None] = mapped_column(Vector(384))
    error: Mapped[str | None]
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "issue_id"], ["issues.organization_id", "issues.id"]
        ),
        checksum(),
        CheckConstraint("(vector IS NULL) <> (error IS NULL)"),
        UniqueConstraint("organization_id", "source", "source_id", "model"),
        Index("ix_vectors_scope", "organization_id", "issue_id", "model"),
    )
