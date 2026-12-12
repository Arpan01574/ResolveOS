"""Each operation owns one transaction and reloads current access."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, false, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resolveos.auth.permissions import Access, Permission
from resolveos.auth.service import memberships
from resolveos.core.errors import Failure
from resolveos.core.logging import correlation
from resolveos.domain.enums import Role
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Event, Membership, Message, User

from .contracts import Kind, Source
from .models import Conflict, Evidence, Record, Revision

# Used by both the ORM and the pre-ranking SQL corpus. New kinds stay private by default.
SHARED_KINDS = (Kind.CLAIM, Kind.REQUIREMENT, Kind.QUESTION)
# Document proofs can also refer to private reviewed lessons. Shared documents
# are independently available through the archive under its own permission check.
SHARED_SOURCES = (Source.MESSAGE,)


@dataclass
class Unit:
    db: AsyncSession
    access: Access
    issue: UUID
    metrics: dict[str, Any]

    @property
    def org(self) -> UUID:
        return self.access.organization_id

    @property
    def actor(self) -> UUID:
        return self.access.user_id

    @property
    def keys(self) -> dict[str, UUID]:
        return dict(organization_id=self.org, issue_id=self.issue, actor_id=self.actor)

    def require(self, *roles: Role) -> None:
        if self.access.role not in roles:
            raise Failure(403, "forbidden")

    def scoped[T: (Message, Event, Record, Revision, Conflict, Evidence)](
        self, model: type[T]
    ) -> Select[tuple[T]]:
        stmt = select(model).where(model.organization_id == self.org, model.issue_id == self.issue)
        if self.access.allows(Permission.ISSUE_AUDIT_READ):
            return stmt
        if model is Evidence:
            return stmt.where(Evidence.source.in_(SHARED_SOURCES))
        if model is Record:
            visible = self.scoped(Evidence).with_only_columns(Evidence.id)
            return stmt.where(
                Record.kind.in_(SHARED_KINDS),
                Record.evidence_id.is_(None) | Record.evidence_id.in_(visible),
            )
        if model is Conflict:
            pair = self.scoped(Record).with_only_columns(Record.id)
            return stmt.where(Conflict.left_id.in_(pair), Conflict.right_id.in_(pair))
        if model is Revision or model is Event:
            # Reasons and audit details can include private investigation results.
            return stmt.where(false())
        return stmt

    async def get[T: (Message, Event, Record, Revision, Conflict, Evidence)](
        self, model: type[T], ref: UUID
    ) -> T:
        if model is Event:
            self.access.require(Permission.ISSUE_AUDIT_READ)
        row: T | None = await self.db.scalar(self.scoped(model).where(model.id == ref))
        if row is None:
            raise Failure(404, "not_found")
        return row

    async def insert[T](self, item: T) -> T:
        self.db.add(item)
        await self.db.flush()
        table = getattr(item, "__tablename__", "")
        if table in {
            "agent_runs",
            "agent_actions",
            "engineering_investigations",
            "engineering_attempts",
            "engineering_verifications",
            "engineering_publications",
            "product_revisions",
            "product_decisions",
            "flow_events",
        }:
            self.metrics[table + "_id"] = str(getattr(item, "id", None))
        return item

    async def version(self, expected: int | None = None) -> int:
        version = (
            await self.db.scalar(
                select(func.max(Revision.version)).where(
                    Revision.organization_id == self.org, Revision.issue_id == self.issue
                )
            )
            or 0
        )
        if expected is not None and expected != version:
            raise Failure(409, "stale_memory")
        return version

    async def log(
        self,
        operation: str,
        record: Record | None = None,
        *,
        conflict: Conflict | None = None,
        evidence_id: UUID | None = None,
        reason: str | None = None,
    ) -> None:
        version = await self.version() + 1
        if version == 1 and operation != "init":
            raise Failure(409, "initialize_first")
        await self.insert(
            Revision(
                **self.keys,
                version=version,
                operation=operation,
                record_id=record.id if record else None,
                conflict_id=conflict.id if conflict else None,
                evidence_id=evidence_id or (record.evidence_id if record else None),
                reason=reason,
            )
        )
        self.metrics["version"] = version


@dataclass(frozen=True)
class Store:
    sessions: async_sessionmaker[AsyncSession]
    organization_id: UUID
    user_id: UUID
    issue_id: UUID

    @asynccontextmanager
    async def transaction(self, operation: str, *, write: bool = False) -> AsyncIterator[Unit]:
        start = time.perf_counter()
        metrics: dict[str, Any] = {
            "request_id": correlation.get(),
            "operation": operation,
            "org": str(self.organization_id),
            "issue": str(self.issue_id),
        }
        try:
            async with self.sessions.begin() as db:
                m = await db.scalar(
                    memberships(self.user_id)
                    .join(User, User.id == self.user_id)
                    .where(User.is_active, Membership.organization_id == self.organization_id)
                )
                if m is None:
                    raise Failure(404, "not_found")
                access = Access(self.user_id, self.organization_id, m.role)
                await fetch(db, access, self.issue_id, lock=write)
                yield Unit(db, access, self.issue_id, metrics)
                if write:
                    # Re-evaluate after waiting for the issue lock and before committing effects.
                    active = (
                        memberships(self.user_id)
                        .join(User, User.id == self.user_id)
                        .where(
                            User.is_active,
                            Membership.organization_id == self.organization_id,
                            Membership.role == access.role,
                        )
                    )
                    if not await db.scalar(active):
                        raise Failure(403, "authority_changed")
        except asyncio.CancelledError:
            metrics["error"] = "cancelled"
            raise
        except IntegrityError as exc:
            metrics["error"] = "integrity"
            raise Failure(409, "memory_integrity") from exc
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            metrics["error"] = "storage"
            raise Failure(503, "memory_storage") from exc
        except Failure as exc:
            metrics["error"] = exc.code
            raise
        finally:
            metrics["duration_ms"] = round((time.perf_counter() - start) * 1000, 2)
            metrics["completed"] = datetime.now(UTC).isoformat()
            logging.getLogger("resolveos.memory").info(json.dumps(metrics))
