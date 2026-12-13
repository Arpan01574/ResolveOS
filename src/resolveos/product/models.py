"""Immutable product history. Only the agent journal has mutable projections."""

from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from resolveos.engineering.models import Base as Base
from resolveos.engineering.models import Details
from resolveos.memory.models import Private, checksum, link, scope


class Product(Private, Base):
    __tablename__ = "product_investigations"
    run_id: Mapped[UUID]
    __table_args__ = (
        *scope(),
        link("run_id", "agent_runs"),
        UniqueConstraint("organization_id", "issue_id"),
    )


class Mandate(Private, Base):
    __tablename__ = "product_mandates"
    reviewer: Mapped[UUID | None]
    generation: Mapped[int]
    __table_args__ = (
        *scope(),
        ForeignKeyConstraint(
            ["organization_id", "reviewer"], ["memberships.organization_id", "memberships.user_id"]
        ),
        UniqueConstraint("issue_id", "generation"),
    )


class Revision(Private, Base):
    __tablename__ = "product_revisions"
    product_id: Mapped[UUID]
    run_id: Mapped[UUID]
    parent_id: Mapped[UUID | None]
    number: Mapped[int]
    digest: Mapped[str]
    document: Mapped[Details] = mapped_column(JSONB)
    reason: Mapped[str]
    __table_args__ = (
        *scope(),
        link("product_id", "product_investigations"),
        link("run_id", "agent_runs"),
        link("parent_id", "product_revisions"),
        UniqueConstraint("issue_id", "number"),
        checksum(),
        CheckConstraint("number between 1 and 100 and jsonb_typeof(document) = 'object'"),
    )


class Bound(Private):
    revision_id: Mapped[UUID]


class Resolution(Bound, Base):
    __tablename__ = "product_resolutions"
    conflict_id: Mapped[UUID]
    mandate_id: Mapped[UUID]
    selected: Mapped[UUID]
    reason: Mapped[str]
    __table_args__ = (
        *scope(),
        link("revision_id", "product_revisions"),
        link("conflict_id", "memory_conflicts"),
        link("selected", "memory_records"),
        link("mandate_id", "product_mandates"),
        UniqueConstraint("conflict_id"),
    )


class Review(Bound, Base):
    __tablename__ = "product_reviews"
    mandate_id: Mapped[UUID]
    interrupt_id: Mapped[UUID]
    digest: Mapped[str]
    __table_args__ = (
        *scope(),
        link("revision_id", "product_revisions"),
        link("mandate_id", "product_mandates"),
        link("interrupt_id", "agent_interrupts"),
        UniqueConstraint("interrupt_id"),
        checksum(),
    )


class Decision(Private, Base):
    __tablename__ = "product_decisions"
    review_id: Mapped[UUID]
    choice: Mapped[str]
    role: Mapped[str]
    reason: Mapped[str]
    __table_args__ = (
        *scope(),
        link("review_id", "product_reviews"),
        UniqueConstraint("review_id"),
        CheckConstraint("choice IN ('APPROVE','REJECT','REQUEST_CHANGES','REQUEST_INFORMATION')"),
    )


class Plan(Bound, Base):
    __tablename__ = "product_plans"
    decision_id: Mapped[UUID]
    digest: Mapped[str]
    proposal: Mapped[Details] = mapped_column(JSONB)
    __table_args__ = (
        *scope(),
        link("revision_id", "product_revisions"),
        link("decision_id", "product_decisions"),
        UniqueConstraint("revision_id", "digest"),
        checksum(),
    )


class Ticket(Bound, Base):
    __tablename__ = "engineering_tickets"
    plan_id: Mapped[UUID]
    key: Mapped[str]
    status: Mapped[str] = mapped_column(default="OPEN")
    __table_args__ = (
        *scope(),
        link("revision_id", "product_revisions"),
        link("plan_id", "product_plans"),
        UniqueConstraint("revision_id", "key"),
        UniqueConstraint("organization_id", "issue_id", "plan_id", "id"),
        CheckConstraint("status='OPEN'"),
    )


def endpoint(name: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["organization_id", "issue_id", "plan_id", name],
        ["engineering_tickets." + key for key in ("organization_id", "issue_id", "plan_id", "id")],
    )


class Dependency(Private, Base):
    __tablename__ = "engineering_ticket_dependencies"
    plan_id: Mapped[UUID]
    ticket_id: Mapped[UUID]
    requires_id: Mapped[UUID]
    __table_args__ = (
        *scope(),
        endpoint("ticket_id"),
        endpoint("requires_id"),
        UniqueConstraint("ticket_id", "requires_id"),
        CheckConstraint("ticket_id<>requires_id"),
    )
