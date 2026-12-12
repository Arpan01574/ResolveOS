"""Active records are projections. Bodies and the operation journal are immutable."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.persistence.models import Message

from .contracts import Data, Kind, Page, Proposal, Source, State, digest, safe
from .models import Conflict, Evidence, Record, Revision
from .store import Store, Unit


class Item(Data):
    id: UUID
    actor_id: UUID
    created_at: datetime
    kind: Kind
    body: str
    state: State
    subject: str | None
    attribute: str | None
    value: str | None
    evidence_id: UUID | None
    answer_id: UUID | None
    replacement_id: UUID | None
    pin: str | None


class Dispute(Data):
    id: UUID
    left_id: UUID
    right_id: UUID
    reason: str
    actor_id: UUID
    created_at: datetime
    resolution: str | None
    resolved_by: UUID | None
    evidence_id: UUID | None


class Change(Data):
    id: UUID
    actor_id: UUID
    created_at: datetime
    version: int
    operation: str
    reason: str | None
    record_id: UUID | None
    conflict_id: UUID | None
    evidence_id: UUID | None


class Core(Data):
    organization_id: UUID
    issue_id: UUID
    version: int
    records: list[Item]
    conflicts: list[Dispute]


def reason_text(reason: str) -> str:
    if not 1 <= len(reason.strip()) <= 120:
        raise Failure(422, "invalid_reason")
    return safe(reason.strip())


async def snapshot(u: Unit) -> Core:
    records = (
        await u.db.scalars(
            u.scoped(Record)
            .where(Record.state != State.SUPERSEDED)
            .order_by(Record.created_at, Record.id)
            .limit(201)
        )
    ).all()
    conflicts = (
        await u.db.scalars(
            u.scoped(Conflict).where(Conflict.resolution.is_(None)).order_by(Conflict.id).limit(101)
        )
    ).all()
    if len(records) > 200 or len(conflicts) > 100:
        raise Failure(409, "working_set_full")
    return Core(
        organization_id=u.org,
        issue_id=u.issue,
        version=await u.version(),
        records=[Item.model_validate(r) for r in records],
        conflicts=[Dispute.model_validate(c) for c in conflicts],
    )


async def from_message(u: Unit, m: Message) -> Evidence:
    existing = await u.db.scalar(
        u.scoped(Evidence).where(Evidence.source == Source.MESSAGE, Evidence.reference == str(m.id))
    )
    if existing:
        return existing
    return await u.insert(
        Evidence(
            **u.keys,
            source=Source.MESSAGE,
            reference=str(m.id),
            occurred=m.created_at,
            digest=digest(safe(m.content)),
            scope_note=f"message {m.sequence_number} by {m.actor_user_id}",
            body=m.content[:1200],
        )
    )


async def register(u: Unit, a: Record, b: Record, reason: str) -> Conflict:
    if a.id == b.id or State.SUPERSEDED in (a.state, b.state):
        raise Failure(422, "invalid_pair")
    left, right = sorted((a.id, b.id))
    existing = await u.db.scalar(
        u.scoped(Conflict).where(Conflict.left_id == left, Conflict.right_id == right)
    )
    if existing:
        return existing
    c = await u.insert(Conflict(**u.keys, left_id=left, right_id=right, reason=reason_text(reason)))
    await u.log("conflict", conflict=c)
    return c


async def add(
    u: Unit,
    kind: Kind,
    body: str,
    evidence: UUID | None = None,
    state: State = State.UNVERIFIED,
    proposal: Proposal | None = None,
) -> Record:
    triple = proposal.triple if proposal else None
    row = await u.insert(
        Record(
            **u.keys,
            kind=kind,
            body=safe(body),
            evidence_id=evidence,
            state=state,
            **(triple.model_dump() if triple else {}),
        )
    )
    await u.log("add", row)
    if triple:
        others = await u.db.scalars(
            u.scoped(Record)
            .where(
                Record.subject == triple.subject,
                Record.attribute == triple.attribute,
                Record.value != triple.value,
                Record.state.not_in([State.DISPUTED, State.SUPERSEDED]),
            )
            .order_by(Record.id)
            .limit(101)
        )
        for other in others:
            await register(u, row, other, "different structured values")
    await snapshot(u)
    return row


DEFAULT_PAGE = Page()


class WorkingMemory:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def initialize(self) -> Core:
        async with self.store.transaction("initialize", write=True) as u:
            if not await u.version():
                m = await u.db.scalar(u.scoped(Message).where(Message.sequence_number == 1))
                if not m:
                    raise Failure(409, "missing_report")
                ev = await from_message(u, m)
                r = await u.insert(
                    Record(
                        organization_id=u.org,
                        issue_id=u.issue,
                        actor_id=m.actor_user_id,
                        kind=Kind.CLAIM,
                        body=ev.body,
                        evidence_id=ev.id,
                    )
                )
                await u.log("init", r)
            return await snapshot(u)

    async def read(self) -> Core:
        async with self.store.transaction("core", write=True) as u:
            return await snapshot(u)

    async def history(self, page: Page = DEFAULT_PAGE) -> list[Change]:
        async with self.store.transaction("revisions") as u:
            rows = await u.db.scalars(
                u.scoped(Revision)
                .order_by(Revision.version.desc())
                .limit(page.limit)
                .offset(page.offset)
            )
            return [Change.model_validate(r) for r in rows]

    async def propose(self, p: Proposal) -> Item:
        async with self.store.transaction("propose", write=True) as u:
            if p.kind not in (Kind.CLAIM, Kind.REQUIREMENT):
                u.require(Role.ENGINEER, Role.ADMIN)
            await u.version(p.expected)
            if p.evidence_id:
                ev = await u.get(Evidence, p.evidence_id)
                if ev.source == Source.EVENT:
                    raise Failure(403, "audit_private")
                if (
                    p.kind == Kind.ATTEMPT
                    and ev.source == Source.EXECUTION
                    and ev.outcome != "FAILED"
                ):
                    raise Failure(409, "not_a_failed_test")
            return Item.model_validate(await add(u, p.kind, p.body, p.evidence_id, proposal=p))

    async def answer(self, question: UUID, message: UUID) -> Item:
        async with self.store.transaction("answer", write=True) as u:
            u.require(Role.ENGINEER, Role.ADMIN)
            q = await u.get(Record, question)
            m = await u.get(Message, message)
            if (
                q.kind != Kind.QUESTION
                or q.answer_id
                or q.state != State.UNVERIFIED
                or m.created_at < q.created_at
            ):
                raise Failure(409, "invalid_answer")
            q.answer_id = (await from_message(u, m)).id
            await u.log("answer", q, evidence_id=q.answer_id)
            return Item.model_validate(q)

    async def pin(self, ref: UUID, reason: str, *, remove: bool = False) -> Item:
        async with self.store.transaction("pin", write=True) as u:
            u.require(Role.ADMIN, Role.ENGINEER)
            r = await u.get(Record, ref)
            if bool(r.pin) != remove or r.state == State.SUPERSEDED:
                raise Failure(409, "pin_state")
            if not remove:
                count = await u.db.scalar(
                    u.scoped(Record)
                    .with_only_columns(func.count(Record.id))
                    .where(Record.pin.is_not(None))
                )
                if count is None or count >= 8 or len(r.body) > 600:
                    raise Failure(409, "pin_limit")
            r.pin = None if remove else reason_text(reason)
            await u.log("unpin" if remove else "pin", r, reason=reason_text(reason))
            return Item.model_validate(r)

    async def reject(self, ref: UUID, reason: str) -> Item:
        async with self.store.transaction("reject", write=True) as u:
            u.require(Role.ADMIN, Role.ENGINEER)
            r = await u.get(Record, ref)
            if r.kind != Kind.HYPOTHESIS or r.state != State.UNVERIFIED:
                raise Failure(409, "invalid_transition")
            r.state = State.REJECTED
            await u.log("reject", r, reason=reason_text(reason))
            return Item.model_validate(r)

    async def supersede(self, ref: UUID, replacement: UUID, reason: str) -> Item:
        async with self.store.transaction("supersede", write=True) as u:
            u.require(Role.ADMIN)
            r, new = await u.get(Record, ref), await u.get(Record, replacement)
            active = await u.db.scalar(
                u.scoped(Conflict).where(
                    Conflict.resolution.is_(None),
                    or_(Conflict.left_id == ref, Conflict.right_id == ref),
                )
            )
            if (
                active
                or r.pin
                or r.kind != new.kind
                or new.created_at <= r.created_at
                or State.SUPERSEDED in (r.state, new.state)
                or r.kind == Kind.CANDIDATE
            ):
                raise Failure(409, "invalid_transition")
            r.replacement_id = new.id
            r.state = State.SUPERSEDED
            await u.log("supersede", r, reason=reason_text(reason))
            return Item.model_validate(r)

    async def conflict(self, a: UUID, b: UUID, reason: str) -> Dispute:
        async with self.store.transaction("conflict", write=True) as u:
            u.require(Role.ENGINEER, Role.ADMIN)
            c = await register(u, await u.get(Record, a), await u.get(Record, b), reason)
            await snapshot(u)
            return Dispute.model_validate(c)

    async def resolve(self, ref: UUID, disputed: UUID, evidence: UUID, reason: str) -> Dispute:
        async with self.store.transaction("resolve", write=True) as u:
            u.require(Role.ADMIN)
            c = await u.get(Conflict, ref)
            ev = await u.get(Evidence, evidence)
            if c.resolution or disputed not in (c.left_id, c.right_id) or ev.source == Source.EVENT:
                raise Failure(409, "invalid_resolution")
            r = await u.get(Record, disputed)
            r.state = State.DISPUTED
            c.resolution = reason_text(reason)
            c.resolved_by = u.actor
            c.evidence_id = evidence
            await u.log("resolve", r, conflict=c, evidence_id=evidence, reason=c.resolution)
            return Dispute.model_validate(c)
