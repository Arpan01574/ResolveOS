from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from resolveos.domain.enums import EventType, Role


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class Identity:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class Mutable:
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.clock_timestamp(), onupdate=func.clock_timestamp()
    )


class Active(Mutable):
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Organization(Identity, Active, Base):
    __tablename__ = "organizations"
    name: Mapped[str] = mapped_column(String(160))
    slug: Mapped[str] = mapped_column(String(63), unique=True)
    __table_args__ = (CheckConstraint("slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="valid_slug"),)


class User(Identity, Active, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), unique=True)
    full_name: Mapped[str] = mapped_column(String(160))
    password_hash: Mapped[str]
    __table_args__ = (CheckConstraint("email = lower(btrim(email))", name="normalized_email"),)


class Membership(Active, Base):
    __tablename__ = "memberships"
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True, index=True)
    role: Mapped[Role] = mapped_column(Enum(Role, native_enum=False, create_constraint=True))
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class Issue(Identity, Mutable, Base):
    __tablename__ = "issues"
    organization_id: Mapped[UUID]
    reported_by: Mapped[UUID]
    title: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(server_default="NEW")
    classification: Mapped[str] = mapped_column(server_default="UNKNOWN")
    version: Mapped[int] = mapped_column(server_default="1")
    __table_args__ = (
        UniqueConstraint("organization_id", "id"),
        ForeignKeyConstraint(
            ["organization_id", "reported_by"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        CheckConstraint(
            "version > 0 AND status IN ('NEW','INVESTIGATING','WAITING_FOR_INPUT','AWAITING_APPROVAL','PROPOSED_RESOLUTION','IN_PROGRESS','BLOCKED','DELIVERED','VALIDATING','CLOSED','REOPENED','ESCALATED','CANCELLED') AND classification IN ('UNKNOWN','BUG','ENHANCEMENT','NEW_FEATURE','CONFIGURATION_OR_OPERATIONAL','DUPLICATE')",
            name="issue_state",
        ),
        Index("ix_issues_feed", "organization_id", "created_at", "id"),
        Index("ix_issues_own", "organization_id", "reported_by", "created_at", "id"),
    )


class Entry(Identity):
    organization_id: Mapped[UUID]
    issue_id: Mapped[UUID]
    actor_user_id: Mapped[UUID]
    sequence_number: Mapped[int]


def entry_constraints() -> tuple[
    ForeignKeyConstraint, ForeignKeyConstraint, UniqueConstraint, CheckConstraint
]:
    return (
        ForeignKeyConstraint(
            ["organization_id", "issue_id"], ["issues.organization_id", "issues.id"]
        ),
        ForeignKeyConstraint(
            ["organization_id", "actor_user_id"],
            ["memberships.organization_id", "memberships.user_id"],
        ),
        UniqueConstraint("issue_id", "sequence_number"),
        CheckConstraint("sequence_number > 0"),
    )


class Message(Entry, Base):
    __tablename__ = "issue_messages"
    message_type: Mapped[str] = mapped_column(server_default="HUMAN")
    content: Mapped[str] = mapped_column(String(10000))
    __table_args__ = (
        Index("ix_words_messages", text("to_tsvector('simple', content)"), postgresql_using="gin"),
        *entry_constraints(),
        CheckConstraint(
            "message_type = 'HUMAN' AND length(btrim(content)) > 0", name="human_message"
        ),
    )


class Event(Entry, Base):
    __tablename__ = "issue_events"
    event_type: Mapped[EventType] = mapped_column(
        Enum(
            EventType,
            native_enum=False,
            create_constraint=True,
            values_callable=lambda enum: [item.value for item in enum],
        )
    )
    request_id: Mapped[UUID]
    __table_args__ = entry_constraints()
