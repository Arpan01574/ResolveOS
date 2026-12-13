"""Serialize edits under the issue lock. Persist positions as attributed ResolveMemory claims."""

from uuid import UUID, uuid4

from resolveos.agent.models import Run
from resolveos.agent.service import event
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.contracts import Kind, Proposal, Source, State, Triple, safe
from resolveos.memory.core import add, from_message, reason_text, register
from resolveos.memory.evidence import capture
from resolveos.memory.models import Conflict, Record
from resolveos.memory.store import Store, Unit
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Message

from .contracts import Assignment, Document, Edit, Position, Readiness, Resolve, Sections
from .evidence import collect, inactive
from .models import Mandate, Resolution, Revision
from .repository import (
    active_role,
    authority,
    checksum,
    current,
    get,
    last_decision,
    latest,
    mandate,
    product,
    verify,
)
from .validation import readiness, structure


async def appoint(store: Store, data: Assignment) -> int:
    async with store.transaction("appoint", write=True) as u:
        u.require(Role.ADMIN)
        p = await product(u)
        if data.reviewer and await active_role(u, data.reviewer) not in (
            Role.ADMIN,
            Role.STAKEHOLDER,
        ):
            raise Failure(403, "reviewer_required")
        m = await mandate(u)
        if m and m.reviewer == data.reviewer:
            return m.generation
        n = m.generation + 1 if m else 1
        row = await u.insert(Mandate(**u.keys, generation=n, reviewer=data.reviewer))
        await event(
            u, await get(u, Run, p.run_id), "PRODUCT_AUTHORITY_CHANGED", mandate=str(row.id)
        )
        await u.log("product_authority")
        return n


async def open_conflicts(u: Unit) -> list[UUID]:
    # ResolveCore disputes also block product review. A separate generic memory decision
    # cannot by itself clear a recorded product dispute.
    return list(
        await u.db.scalars(
            u.scoped(Conflict)
            .with_only_columns(Conflict.id)
            .where(Conflict.resolution.is_(None))
            .order_by(Conflict.id)
            .limit(101)
        )
    )


async def assess(u: Unit, row: Revision) -> Readiness:
    doc = verify(row)
    extra = []
    m = await mandate(u)
    if (
        not m
        or m.reviewer != doc.reviewer
        or not m.reviewer
        or await active_role(u, m.reviewer) not in (Role.ADMIN, Role.STAKEHOLDER)
    ):
        extra.append("assign_reviewer")
    if (await fetch(u.db, u.access, u.issue)).version != doc.issue_version:
        extra.append("refresh_input")
    if await open_conflicts(u):
        extra.append("resolve_conflicts")
    if await inactive(u, doc.sources):
        extra.append("refresh_policy_sources")
    return readiness(doc, extra)


async def position(u: Unit, p: Position) -> UUID:
    msg = await u.get(Message, p.message)
    ev = await from_message(u, msg)
    claim = Proposal(
        kind=Kind.REQUIREMENT,
        body=ev.body,
        evidence_id=ev.id,
        triple=Triple(subject=p.subject(), attribute=p.attribute, value=p.value),
    )
    record = await add(u, claim.kind, claim.body, ev.id, proposal=claim)
    return record.id


async def save(u: Unit, r: Run, edit: Edit, *, resolution: Resolve | None = None) -> Revision:
    if resolution is None:
        u.require(Role.ADMIN, Role.ENGINEER)
    if "product" not in r.capabilities or r.organization_id != u.org or r.issue_id != u.issue:
        raise Failure(403, "product_run_required")
    safe(edit.model_dump_json())
    p = await product(u)
    old = await latest(u)
    if (old.number if old else 0) != edit.expected:
        raise Failure(409, "stale_revision")
    before = verify(old) if old else None
    prior = before.sections if before else Sections()
    s = Sections.model_validate(prior.model_dump() | edit.sections.model_dump(exclude_unset=True))
    owners = structure(s)
    if before:
        existing = structure(prior)
        if any(existing.get(i, k) != k for i, k in owners.items()):
            raise Failure(409, "criterion_moved")
    positions = before.positions.copy() if before else {}
    for item in edit.positions:
        if item.requirement not in s.requirements:
            raise Failure(422, "unknown_requirement")
        if item not in positions.values():
            positions[await position(u, item)] = item
    for a, b in edit.possible_conflicts:
        if a not in positions or b not in positions:
            raise Failure(422, "missing_positions")
        await register(u, await u.get(Record, a), await u.get(Record, b), "possible contradiction")
    resolved = before.resolutions.copy() if before else {}
    if resolution:
        resolved[resolution.conflict] = resolution.selected
    conflicts = set(await open_conflicts(u))
    if before:
        # Generic ResolveMemory disputes are governed by the memory service. Require
        # a separate product decision for disputes between product positions.
        linked = await u.db.scalars(
            u.scoped(Conflict)
            .where(
                Conflict.id.in_(before.conflicts),
                Conflict.left_id.in_(positions.keys()),
                Conflict.right_id.in_(positions.keys()),
            )
            .with_only_columns(Conflict.id)
        )
        conflicts.update(c for c in linked if c not in resolved)
    for ref in resolved.values():
        chosen = positions[ref]
        req = s.requirements.get(chosen.requirement)
        if (
            not req
            or chosen.message not in req.sources
            or (chosen.attribute == "access" and chosen.value != req.access)
        ):
            raise Failure(409, "conflicting_decision")
    report = await u.db.scalar(u.scoped(Message).where(Message.sequence_number == 1))
    if not report:
        raise Failure(409, "missing_objective")
    m = await mandate(u)
    approved = await last_decision(u, approved=True)
    doc = Document(
        request=report.id,
        original=report.content[:1200],
        issue_version=(await fetch(u.db, u.access, u.issue)).version,
        sections=s,
        sources=await collect(u, s, positions, report),
        positions=positions,
        conflicts=sorted(conflicts),
        resolutions=resolved,
        previous_approval=approved.id if approved else None,
        reviewer=m.reviewer if m else None,
    )
    if len(doc.model_dump_json().encode()) > 64000:
        raise Failure(422, "document_limit")
    if before == doc:
        raise Failure(409, "unchanged_revision")
    row = Revision(
        **u.keys,
        id=uuid4(),
        run_id=r.id,
        product_id=p.id,
        parent_id=old.id if old else None,
        number=edit.expected + 1,
        reason=edit.reason,
        document=doc.model_dump(mode="json"),
    )
    row.digest = checksum(row)
    await u.insert(row)
    ev = await capture(
        u, Source.EVENT, str(row.id), f"PRD revision {row.number} {row.digest}", "product_revision"
    )
    await u.log("product_revision", evidence_id=ev.id)
    if conflicts - set(before.conflicts if before else []):
        await event(u, r, "REQUIREMENT_CONFLICT_DETECTED", number=row.number)
    await event(u, r, "PRD_REVISION_CREATED", number=row.number, digest=row.digest)
    return row


async def resolve(store: Store, x: Resolve) -> int:
    async with store.transaction("product_resolution", write=True) as u:
        m = await authority(u, actor=True)
        row = await current(u, x.expected)
        from .governance import readable

        await readable(u, row)
        doc = verify(row)
        if x.conflict not in doc.conflicts:
            raise Failure(409, "conflict_closed")
        pair = await u.get(Conflict, x.conflict)
        ids = {pair.left_id, pair.right_id}
        if x.selected not in ids or not ids <= doc.positions.keys() or not m.reviewer:
            raise Failure(422, "invalid_resolution")
        chosen = doc.positions[x.selected]
        other = await u.get(Record, (ids - {x.selected}).pop())
        if (
            chosen.message not in x.replacement.sources
            or doc.positions[other.id].message in x.replacement.sources
        ):
            raise Failure(422, "decision_sources")
        selected = await u.get(Record, x.selected)
        if pair.resolution:
            raise Failure(409, "conflict_closed")
        pair.resolution = reason_text(x.reason)
        pair.resolved_by = u.actor
        pair.evidence_id = selected.evidence_id
        other.state = State.DISPUTED
        await u.log("product_resolution", other, conflict=pair, reason=pair.resolution)
        r = await get(u, Run, row.run_id)
        edit = Edit(
            expected=x.expected,
            reason="Resolution - " + x.reason,
            sections=Sections(
                requirements=doc.sections.requirements | {chosen.requirement: x.replacement}
            ),
        )
        new = await save(u, r, edit, resolution=x)
        await u.insert(
            Resolution(
                **u.keys,
                revision_id=new.id,
                mandate_id=m.id,
                conflict_id=pair.id,
                selected=x.selected,
                reason=x.reason,
            )
        )
        await event(u, r, "PRODUCT_CONFLICT_RESOLVED", number=new.number)
        return new.number
