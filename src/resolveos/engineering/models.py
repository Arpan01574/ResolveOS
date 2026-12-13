"""Scope every reference to the originating organization and issue."""

from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from resolveos.memory.models import Base as Base
from resolveos.memory.models import Private, link, scope

type Details = dict[str, Any]


class Investigation(Private, Base):
    __tablename__ = "engineering_investigations"
    run_id: Mapped[UUID] = mapped_column(unique=True)
    repository: Mapped[str]
    baseline: Mapped[str]
    profile: Mapped[str]
    objective: Mapped[Details] = mapped_column(JSONB)
    __table_args__ = (*scope(), link("run_id", "agent_runs"))


class Entry(Private):
    investigation_id: Mapped[UUID]


class Attempt(Entry, Base):
    __tablename__ = "engineering_attempts"
    number: Mapped[int]
    workspace: Mapped[UUID] = mapped_column(unique=True)
    candidate: Mapped[str]
    patch: Mapped[str]
    diff: Mapped[str]
    proposal: Mapped[Details] = mapped_column(JSONB)
    __table_args__ = (
        *scope(),
        link("investigation_id", "engineering_investigations"),
        link("id", "agent_actions"),
        UniqueConstraint("investigation_id", "number"),
        UniqueConstraint("investigation_id", "candidate"),
        CheckConstraint("number BETWEEN 1 AND 3"),
    )


class Verification(Entry, Base):
    __tablename__ = "engineering_verifications"
    attempt_id: Mapped[UUID | None]
    workspace: Mapped[UUID]
    candidate: Mapped[str]
    status: Mapped[str]
    report: Mapped[Details] = mapped_column(JSONB)
    __table_args__ = (
        *scope(),
        link("investigation_id", "engineering_investigations"),
        link("attempt_id", "engineering_attempts"),
        link("id", "agent_actions"),
        UniqueConstraint("investigation_id", "workspace"),
    )


class Publication(Entry, Base):
    __tablename__ = "engineering_publications"
    attempt_id: Mapped[UUID] = mapped_column(unique=True)
    verification_id: Mapped[UUID]
    interrupt_id: Mapped[UUID] = mapped_column(unique=True)
    binding: Mapped[str] = mapped_column(unique=True)
    target: Mapped[Details] = mapped_column(JSONB)
    review: Mapped[Details] = mapped_column(JSONB)
    status: Mapped[str]
    outcome: Mapped[Details] = mapped_column(JSONB, default=dict)
    __table_args__ = (
        *scope(),
        link("investigation_id", "engineering_investigations"),
        link("attempt_id", "engineering_attempts"),
        link("verification_id", "engineering_verifications"),
        link("interrupt_id", "agent_interrupts"),
    )
