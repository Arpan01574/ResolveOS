"""Trusted collectors record observations, never business truth or issue outcomes."""

import asyncio
import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select

from resolveos.auth.permissions import Permission
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.persistence.models import Event, Message
from resolveos.sandbox.controller import Result, record
from resolveos.sandbox.profiles import SUITES

from .contracts import Approval, Capture, Data, Kind, Source, State, digest, safe
from .core import Item, add, from_message
from .models import Document, Evidence
from .store import Store, Unit


class Proof(Data):
    id: UUID
    source: Source
    reference: str
    scope_note: str
    body: str
    digest: str
    outcome: str | None
    occurred: datetime
    created_at: datetime
    actor_id: UUID


def validate_result(result: Result) -> str:
    checks = result.checks
    passed = sum(checks.values())
    status = result.status
    completed = status in ("PASSED", "FAILED")
    if (
        not result.finished_at
        or not result.finished_at.tzinfo
        or not result.started_at.tzinfo
        or result.finished_at < result.started_at
        or status == "RUNNING"
        or result.cleanup == "pending"
        or result.tests_skipped
        or result.duration_ms < 0
        or (not completed and status != "INFRASTRUCTURE_ERROR" and bool(checks))
        or (status == "INFRASTRUCTURE_ERROR" and not result.error)
        or (
            result.error == "docker_cli_missing"
            and (checks or result.container_exit_code is not None)
        )
        or any(
            not re.fullmatch("[0-9a-f]{64}", d)
            for d in (result.baseline_digest, result.candidate_digest)
        )
        or (result.suite not in SUITES and status != "REJECTED")
        or (passed, len(checks) - passed) != (result.tests_passed, result.tests_failed)
        or (checks and set(checks) != set(SUITES.get(result.suite, ())))
        or (
            completed
            and (
                not checks
                or (status == "PASSED") != all(checks.values())
                or result.container_exit_code != int(status == "FAILED")
                or result.cleanup != "clean"
                or result.error
            )
        )
    ):
        raise Failure(422, "invalid_execution")
    return safe(
        f"{result.suite} {status} error={result.error} exit={result.container_exit_code} passed={passed} failed={result.tests_failed}"
    )[:1200]


async def document(u: Unit, ref: UUID) -> Document:
    doc = await u.db.scalar(
        select(Document).where(
            Document.organization_id == u.org,
            or_(Document.issue_id == u.issue, Document.issue_id.is_(None)),
            Document.id == ref,
        )
    )
    if not doc or (
        (doc.candidate_id or doc.origin == "reviewed_prd")
        and not u.access.allows(Permission.ISSUE_AUDIT_READ)
    ):
        raise Failure(404, "not_found")
    if digest(doc.body) != doc.digest:
        raise Failure(409, "digest_mismatch")
    return doc


async def capture(
    u: Unit,
    source: Source,
    ref: str,
    body: str,
    scope: str,
    *,
    occurred: datetime | None = None,
    raw: str | None = None,
    outcome: str | None = None,
) -> Evidence:
    fingerprint = digest(raw or body)
    existing = await u.db.scalar(
        u.scoped(Evidence).where(
            Evidence.source == source, Evidence.reference == ref, Evidence.digest == fingerprint
        )
    )
    if existing:
        return existing
    return await u.insert(
        Evidence(
            **u.keys,
            source=source,
            reference=safe(ref),
            body=safe(body)[:1200],
            scope_note=safe(scope),
            occurred=occurred or datetime.now(UTC),
            digest=fingerprint,
            outcome=outcome,
        )
    )


class EvidenceService:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def get(self, ref: UUID) -> Proof:
        async with self.store.transaction("evidence") as u:
            e = await u.get(Evidence, ref)
            if (
                e.source == Source.MESSAGE
                and digest((await u.get(Message, UUID(e.reference))).content) != e.digest
            ):
                raise Failure(409, "digest_mismatch")
            if e.source == Source.DOCUMENT:
                if (await document(u, UUID(e.reference))).digest != e.digest:
                    raise Failure(409, "digest_mismatch")
            return Proof.model_validate(e)

    async def link(self, source: Source, ref: UUID) -> Proof:
        async with self.store.transaction("link", write=True) as u:
            u.require(Role.ADMIN, Role.ENGINEER)
            if source == Source.MESSAGE:
                e = await from_message(u, await u.get(Message, ref))
            elif source == Source.EVENT:
                event = await u.get(Event, ref)
                e = await capture(
                    u,
                    source,
                    str(ref),
                    event.event_type.value,
                    str(event.request_id),
                    occurred=event.created_at,
                )
            elif source == Source.DOCUMENT:
                doc = await document(u, ref)
                e = await capture(
                    u,
                    source,
                    str(ref),
                    doc.body,
                    f"{doc.key} v{doc.version} {doc.approval}",
                    occurred=doc.created_at,
                )
            else:
                raise Failure(422, "invalid_source")
            return Proof.model_validate(e)

    async def observe(self, data: Capture) -> Item:
        async with self.store.transaction("capture", write=True) as u:
            u.require(Role.ENGINEER, Role.ADMIN)
            e = await capture(
                u, data.source, data.reference, data.excerpt, data.scope, raw=data.model_dump_json()
            )
            return Item.model_validate(await add(u, Kind.OBSERVATION, e.body, e.id, State.VERIFIED))

    async def decision(self, ref: UUID) -> Item:
        async with self.store.transaction("decision", write=True) as u:
            u.require(Role.ADMIN)
            doc = await document(u, ref)
            if doc.approval != Approval.APPROVED:
                raise Failure(409, "approval_required")
            e = await capture(
                u,
                Source.DOCUMENT,
                str(ref),
                doc.body,
                f"{doc.key} v{doc.version} approved",
                occurred=doc.created_at,
            )
            return Item.model_validate(
                await add(
                    u,
                    Kind.DECISION,
                    f"Approval reference {doc.key} v{doc.version} ({ref})",
                    e.id,
                    State.SUPPORTED,
                )
            )

    async def execution(
        self,
        workspace: UUID,
        execution: UUID,
        expected_digest: str,
        *,
        bind_unassigned: bool = False,
    ) -> Proof:
        async with self.store.transaction("execution", write=True) as u:
            u.require(Role.ADMIN)
            try:
                result = await asyncio.to_thread(record, workspace, execution)
            except (OSError, ValueError) as exc:
                raise Failure(422, "invalid_artifact") from exc
            if result.issue_id != u.issue and not (
                bind_unassigned
                and result.issue_id is None
                and result.status == "INFRASTRUCTURE_ERROR"
                and not result.checks
                and result.container_exit_code is None
            ):
                raise Failure(404, "not_found")
            raw = result.model_dump_json()
            if digest(raw) != expected_digest:
                raise Failure(409, "digest_mismatch")
            e = await capture(
                u,
                Source.EXECUTION,
                str(execution),
                validate_result(result),
                str(workspace),
                occurred=result.finished_at,
                raw=raw,
                outcome=result.status,
            )
            return Proof.model_validate(e)
