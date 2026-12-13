"""Issue-scoped operational projections and immutable evidence for ResolveFlow."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from resolveos.engineering.models import Details
from resolveos.memory.models import Private, link, scope
from resolveos.product.models import Base as Base


def member(key: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", key], ["memberships.organization_id", "memberships.user_id"]
    )


class Case(Private, Base):
    __tablename__ = "flow_cases"
    owner: Mapped[UUID | None]
    sequence: Mapped[int] = mapped_column(default=0)
    cycle: Mapped[int] = mapped_column(default=1)
    __table_args__ = (
        *scope(),
        member("owner"),
        UniqueConstraint("issue_id"),
        CheckConstraint("cycle>0 AND sequence>=0"),
    )


class Change(Private, Base):
    __tablename__ = "flow_events"
    sequence: Mapped[int]
    cycle: Mapped[int]
    version: Mapped[int]
    kind: Mapped[str]
    before: Mapped[str]
    after: Mapped[str]
    reason: Mapped[str]
    detail: Mapped[Details] = mapped_column(JSONB)
    job_id: Mapped[UUID | None]
    __table_args__ = (
        *scope(),
        link("job_id", "flow_jobs"),
        UniqueConstraint("issue_id", "sequence"),
    )


class Work(Private, Base):
    __tablename__ = "flow_tickets"
    ticket_id: Mapped[UUID]
    owner: Mapped[UUID | None]
    state: Mapped[str] = mapped_column(default="OPEN")
    version: Mapped[int] = mapped_column(default=1)
    __table_args__ = (
        *scope(),
        link("ticket_id", "engineering_tickets"),
        member("owner"),
        UniqueConstraint("ticket_id"),
        CheckConstraint(
            "version>0 AND state IN ('OPEN','READY','IN_PROGRESS','IN_REVIEW','DONE','CANCELLED','SUPERSEDED')"
        ),
    )


class Block(Private, Base):
    __tablename__ = "flow_blockers"
    key: Mapped[str]
    category: Mapped[str]
    ticket_id: Mapped[UUID | None]
    reason: Mapped[str]
    responsible: Mapped[UUID | None]
    resolved: Mapped[datetime | None]
    resolution: Mapped[str | None]
    __table_args__ = (
        *scope(),
        member("responsible"),
        link("ticket_id", "engineering_tickets"),
        Index(
            "ix_flow_active_block",
            "organization_id",
            "issue_id",
            "key",
            unique=True,
            postgresql_where=text("resolved IS NULL"),
        ),
    )


class Notice(Private, Base):
    __tablename__ = "flow_notices"
    recipient: Mapped[UUID]
    key: Mapped[str]
    category: Mapped[str]
    message: Mapped[str]
    read_at: Mapped[datetime | None]
    __table_args__ = (
        *scope(),
        member("recipient"),
        UniqueConstraint("issue_id", "recipient", "key"),
        Index("ix_flow_inbox", "organization_id", "recipient", "created_at"),
    )


class Job(Private, Base):
    __tablename__ = "flow_jobs"
    kind: Mapped[str]
    key: Mapped[str]
    priority: Mapped[int]
    due: Mapped[datetime]
    state: Mapped[str] = mapped_column(default="PENDING")
    cycle: Mapped[int]
    max_attempts: Mapped[int]
    generation: Mapped[int] = mapped_column(default=0)
    worker: Mapped[str | None]
    heartbeat: Mapped[datetime | None]
    expires: Mapped[datetime | None]
    error: Mapped[str | None]
    run_id: Mapped[UUID | None]
    interrupt_id: Mapped[UUID | None]
    blocker_id: Mapped[UUID | None]
    ordinal: Mapped[int] = mapped_column(default=0)
    campaign: Mapped[str | None]
    __table_args__ = (
        *scope(),
        link("run_id", "agent_runs"),
        link("interrupt_id", "agent_interrupts"),
        link("blocker_id", "flow_blockers"),
        UniqueConstraint("issue_id", "key"),
        CheckConstraint(
            "kind IN ('TRACK','REMIND','RESUME','POLL') AND state IN ('PENDING','RUNNING','RETRY','SUCCEEDED','DEAD_LETTER','CANCELLED','PAUSED')"
        ),
        CheckConstraint(
            "max_attempts BETWEEN 1 AND 10 AND generation BETWEEN 0 AND max_attempts AND ordinal BETWEEN 0 AND 10"
        ),
        CheckConstraint("(state='RUNNING')=(expires IS NOT NULL AND worker IS NOT NULL)"),
        CheckConstraint(
            "(kind='REMIND')=(blocker_id IS NOT NULL) AND (kind IN ('RESUME','POLL'))=(run_id IS NOT NULL)"
        ),
        Index("ix_flow_due", "organization_id", "state", "due", "priority"),
        Index(
            "ix_flow_expired",
            "organization_id",
            "expires",
            postgresql_where=text("state='RUNNING'"),
        ),
    )


class Attempt(Private, Base):
    __tablename__ = "flow_attempts"
    job_id: Mapped[UUID]
    generation: Mapped[int]
    worker: Mapped[str]
    outcome: Mapped[str]
    error: Mapped[str | None]
    delay_ms: Mapped[int]
    duration_ms: Mapped[int]
    __table_args__ = (
        *scope(),
        link("job_id", "flow_jobs"),
        UniqueConstraint("job_id", "generation", "outcome"),
    )


class Target(Private, Base):
    __tablename__ = "flow_targets"
    cycle: Mapped[int]
    version: Mapped[int]
    number: Mapped[int]
    report: Mapped[UUID]
    kind: Mapped[str]
    definition: Mapped[Details] = mapped_column(JSONB)
    revision_id: Mapped[UUID | None]
    plan_id: Mapped[UUID | None]
    verification_id: Mapped[UUID | None]
    __table_args__ = (
        *scope(),
        link("revision_id", "product_revisions"),
        link("plan_id", "product_plans"),
        link("verification_id", "engineering_verifications"),
        UniqueConstraint("issue_id", "number"),
        CheckConstraint("kind IN ('OPERATIONAL','PRODUCT','REPAIR','DUPLICATE')"),
    )


class Delivery(Private, Base):
    __tablename__ = "flow_deliveries"
    target_id: Mapped[UUID]
    environment: Mapped[str]
    artifact: Mapped[str]
    proof: Mapped[UUID]
    binding: Mapped[str]
    __table_args__ = (
        *scope(),
        link("target_id", "flow_targets"),
        link("proof", "flow_events"),
        UniqueConstraint("target_id"),
        UniqueConstraint("binding"),
    )


class Validation(Private, Base):
    __tablename__ = "flow_validations"
    delivery_id: Mapped[UUID]
    outcome: Mapped[str]
    data: Mapped[Details] = mapped_column(JSONB)
    __table_args__ = (
        *scope(),
        link("delivery_id", "flow_deliveries"),
        UniqueConstraint("delivery_id"),
    )


class Response(Private, Base):
    __tablename__ = "flow_responses"
    validation_id: Mapped[UUID]
    outcome: Mapped[str]
    reason: Mapped[str]
    __table_args__ = (
        *scope(),
        link("validation_id", "flow_validations"),
        UniqueConstraint("validation_id"),
    )


class Relation(Private, Base):
    __tablename__ = "flow_links"
    related: Mapped[UUID]
    kind: Mapped[str]
    reason: Mapped[str]
    __table_args__ = (
        *scope(),
        ForeignKeyConstraint(
            ["organization_id", "related"], ["issues.organization_id", "issues.id"]
        ),
        CheckConstraint(
            "issue_id<>related AND kind IN ('POTENTIAL','DUPLICATE','RELATED','RECURRENCE','DISTINCT')"
        ),
        UniqueConstraint("issue_id", "related", "kind"),
        Index(
            "ix_flow_canonical", "issue_id", unique=True, postgresql_where=text("kind='DUPLICATE'")
        ),
    )


class Pulse(Base):
    """Operational observation only. Never used as proof of a claim."""

    __tablename__ = "worker_pulses"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    organization_id: Mapped[UUID]
    profile: Mapped[str]
    beat: Mapped[datetime]
    deadline: Mapped[datetime]
    running: Mapped[bool]
    active: Mapped[int]
    failures: Mapped[int]
    __table_args__ = (
        ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
        CheckConstraint("active BETWEEN 0 AND 8"),
        CheckConstraint("failures>=0"),
        Index("ix_worker_pulses_org", "organization_id", "beat"),
    )
