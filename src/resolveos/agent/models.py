"""Append-only events, plus durable execution projections and ordered calls."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from resolveos.flow.models import Base as Base
from resolveos.memory.models import Private, link, scope

type Payload = dict[str, Any]


class Run(Private, Base):
    __tablename__ = "agent_runs"
    thread: Mapped[UUID] = mapped_column(default=uuid4, unique=True)
    status: Mapped[str] = mapped_column(default="CREATED")
    objective: Mapped[str]
    capabilities: Mapped[list[str]] = mapped_column(JSONB)
    limits: Mapped[Payload] = mapped_column(JSONB)
    spend: Mapped[Payload] = mapped_column(JSONB)
    model: Mapped[str]
    plan: Mapped[Payload] = mapped_column(JSONB, default=dict)
    disposition: Mapped[Payload] = mapped_column(JSONB, default=dict)
    conclusion: Mapped[Payload] = mapped_column(JSONB, default=dict)
    deadline: Mapped[datetime]
    waiting_since: Mapped[datetime | None]
    checkpoint: Mapped[str | None]
    __table_args__ = (
        *scope(),
        CheckConstraint(
            "status IN ('CREATED','RUNNING','WAITING_FOR_INPUT','WAITING_FOR_REVIEW','COMPLETED','HANDOFF_REQUIRED','ESCALATED','BUDGET_EXHAUSTED','FAILED','CANCELLED')"
        ),
        Index(
            "one_active_investigation",
            "organization_id",
            "issue_id",
            unique=True,
            postgresql_where=text(
                "status IN ('CREATED','RUNNING','WAITING_FOR_INPUT','WAITING_FOR_REVIEW')"
            ),
        ),
    )


class Child(Private):
    run_id: Mapped[UUID]


class Action(Child, Base):
    __tablename__ = "agent_actions"
    step: Mapped[int]
    status: Mapped[str]
    source_version: Mapped[int]
    memory_version: Mapped[int]
    decision: Mapped[Payload | None] = mapped_column(JSONB)
    usage: Mapped[Payload] = mapped_column(JSONB)
    observation: Mapped[Payload] = mapped_column(JSONB, default=dict)
    fingerprint: Mapped[str | None]
    finished: Mapped[datetime | None]
    __table_args__ = (
        *scope(),
        link("run_id", "agent_runs"),
        UniqueConstraint("run_id", "step"),
        CheckConstraint(
            "step>0 AND status IN ('RESERVED','PROPOSED','RUNNING','REJECTED','SUCCEEDED','FAILED','TIMED_OUT','INFRASTRUCTURE_ERROR','UNKNOWN_OUTCOME','CANCELLED')"
        ),
    )


class Progress(Child, Base):
    __tablename__ = "agent_events"
    sequence: Mapped[int]
    kind: Mapped[str]
    detail: Mapped[Payload] = mapped_column(JSONB)
    __table_args__ = (
        *scope(),
        link("run_id", "agent_runs"),
        UniqueConstraint("run_id", "sequence"),
    )


class Interrupt(Child, Base):
    __tablename__ = "agent_interrupts"
    action_id: Mapped[UUID]
    question_id: Mapped[UUID | None]
    category: Mapped[str]
    prompt: Mapped[str]
    key: Mapped[str]
    binding: Mapped[str]
    version: Mapped[int]
    memory_version: Mapped[int]
    status: Mapped[str] = mapped_column(default="PENDING")
    reply_id: Mapped[UUID | None]
    responded_at: Mapped[datetime | None]
    __table_args__ = (
        *scope(),
        link("run_id", "agent_runs"),
        link("action_id", "agent_actions"),
        link("question_id", "memory_records"),
        UniqueConstraint("action_id"),
        Index("one_pending", "run_id", unique=True, postgresql_where=text("status='PENDING'")),
        CheckConstraint(
            "status IN ('PENDING','ANSWER','PARTIAL','APPROVE','DENY','CANCELLED','STALE')"
        ),
    )
