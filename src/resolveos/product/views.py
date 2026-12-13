"""Bounded projections for the operator, authenticated API and model context."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from resolveos.agent.models import Action, Interrupt, Payload, Progress
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.contracts import Data, Key
from resolveos.memory.models import Conflict
from resolveos.memory.store import Store, Unit
from resolveos.persistence.models import Message

from .governance import approved, readable
from .models import Decision, Plan, Resolution, Review, Revision, Ticket
from .repository import get, last_decision, latest, product, scoped, verify
from .revisions import assess
from .tickets import batch, tickets
from .validation import changes, markdown


class View(Data):
    view: Literal[
        "status",
        "history",
        "source",
        "document",
        "compare",
        "conflicts",
        "approvals",
        "tickets",
        "trace",
        "handoff",
        "markdown",
        "plans",
        "requirement",
        "ticket",
        "progress",
    ] = "status"
    number: int | None = Field(None, ge=1, le=100)
    base: int | None = Field(None, ge=1, le=100)
    key: Key | None = None
    ticket: UUID | None = None
    source: UUID | None = None


async def status(u: Unit, row: Revision | None) -> Payload:
    if row is None:
        return dict(number=0, state="DISCOVERY", blockers=["draft_required"])
    gate = await assess(u, row)
    d = await last_decision(u, row)
    valid = False
    if d and d.choice == "APPROVE" and gate.ready:
        try:
            await approved(u, row)
            valid = True
        except Failure as exc:
            if exc.code not in ("reviewer_required", "obsolete_approval"):
                raise
    state = "APPROVED" if valid else "DRAFT" if not gate.ready else "REVIEWABLE"
    if not d and gate.ready:
        interrupts = (
            scoped(u, Review)
            .where(Review.revision_id == row.id)
            .with_only_columns(Review.interrupt_id)
        )
        if await u.db.scalar(
            scoped(u, Interrupt).where(Interrupt.id.in_(interrupts), Interrupt.status == "PENDING")
        ):
            state = "WAITING_FOR_REVIEW"
    if d and not valid:
        state = "STALE" if d.choice == "APPROVE" else d.choice
    return dict(
        number=row.number,
        digest=row.digest,
        revision=str(row.id),
        product=str(row.product_id),
        state=state,
        decision=str(d.id) if d else None,
        reviewer=row.document["reviewer"],
        **gate.model_dump(),
        requirements=list(row.document["sections"]["requirements"]),
        conflicts=row.document["conflicts"],
    )


async def approvals(u: Unit, row: Revision) -> list[Payload]:
    result = []
    for review in await u.db.scalars(
        scoped(u, Review)
        .where(Review.revision_id == row.id)
        .order_by(Review.created_at.desc())
        .limit(100)
    ):
        i = await get(u, Interrupt, review.interrupt_id)
        d = await u.db.scalar(scoped(u, Decision).where(Decision.review_id == review.id))
        result.append(
            dict(
                run=i.run_id,
                interrupt=i.id,
                binding=i.binding,
                digest=review.digest,
                mandate=review.mandate_id,
                question=i.prompt,
                status=d.choice if d else i.status,
                decision=d.id if d else None,
                reviewer=d.actor_id if d else None,
                role=d.role if d else None,
                reason=d.reason if d else None,
                at=d.created_at if d else i.created_at,
            )
        )
    return result


async def conflicts(u: Unit, row: Revision) -> list[Payload]:
    doc = verify(row)
    result = []
    for ref in [*doc.conflicts, *doc.resolutions]:
        pair = await u.get(Conflict, ref)
        item: Payload = {"id": str(ref), "reason": pair.reason, "positions": []}
        for key in (pair.left_id, pair.right_id):
            if key in doc.positions:
                pos = doc.positions[key]
                msg = await u.get(Message, pos.message)
                item["positions"].append(
                    dict(
                        id=str(key),
                        actor=str(msg.actor_user_id),
                        statement=msg.content[:1200],
                        **pos.model_dump(mode="json"),
                    )
                )
        if ref in doc.resolutions:
            d = await u.db.scalar(scoped(u, Resolution).where(Resolution.conflict_id == ref))
            if d:
                item.update(
                    selected=str(d.selected),
                    by=str(d.actor_id),
                    at=d.created_at.isoformat(),
                    resolution=d.reason,
                    revision=str(d.revision_id),
                )
        result.append(item)
    return result


async def compare(u: Unit, row: Revision, base: int) -> Payload:
    old = await latest(u, base)
    if not old or base >= row.number:
        raise Failure(422, "invalid_comparison")
    await readable(u, old)
    delta = changes(old.document, row.document)
    affected = set(delta["removed"]) | set(delta["changed"])
    impact = []
    if u.access.role in (Role.ADMIN, Role.ENGINEER):
        for ticket in await tickets(u, old):
            direct = affected.intersection(ticket["work"]["coverage"])
            if direct or delta["sections"]:
                impact.append(
                    dict(
                        ticket=ticket["id"],
                        direct=sorted(direct),
                        action="reassess" if direct else "review shared dependencies",
                    )
                )
    return dict(base=base, number=row.number, changes=delta, impact=impact)


async def read(u: Unit, x: View) -> Payload:
    p = await product(u)
    if x.view == "progress":
        kinds = [
            "PRODUCT_DISCOVERY_STARTED",
            "PRD_REVISION_CREATED",
            "REQUIREMENT_CONFLICT_DETECTED",
            "PRODUCT_CONFLICT_RESOLVED",
            "PRD_APPROVAL_REQUESTED",
            "PRD_APPROVE",
            "PRD_REJECT",
            "PRD_REQUEST_INFORMATION",
            "PRD_REQUEST_CHANGES",
            "TICKET_PLAN_VALIDATED",
            "ENGINEERING_TICKETS_CREATED",
            "PRODUCT_HANDOFF_CREATED",
        ]
        events = await u.db.scalars(
            scoped(u, Progress)
            .where(Progress.kind.in_(kinds))
            .order_by(Progress.created_at.desc())
            .limit(50)
        )
        return dict(progress=[dict(kind=e.kind, at=e.created_at) for e in events])
    u.require(Role.ADMIN, Role.STAKEHOLDER, Role.ENGINEER)
    row = await latest(u, x.number)
    if u.access.role == Role.STAKEHOLDER:
        if not row or x.view not in {
            "status",
            "document",
            "markdown",
            "approvals",
            "compare",
            "conflicts",
        }:
            raise Failure(403, "forbidden")
        await readable(u, row)
    if x.view == "history":
        return dict(
            product=p.id,
            revisions=[
                dict(
                    id=r.id,
                    parent=r.parent_id,
                    number=r.number,
                    digest=r.digest,
                    actor=r.actor_id,
                    reason=r.reason,
                    at=r.created_at,
                )
                for r in await u.db.scalars(
                    scoped(u, Revision).order_by(Revision.number).limit(100)
                )
            ],
        )
    if x.view == "status":
        if x.number is not None:
            raise Failure(422, "current_status_only")
        return await status(u, row)
    if x.view == "ticket" and x.ticket:
        t = await get(u, Ticket, x.ticket)
        row = await get(u, Revision, t.revision_id)
        verify(row)
        return next(item for item in await tickets(u, row) if item["id"] == str(t.id))
    if not row:
        if x.view == "handoff":
            return await status(u, None)
        raise Failure(404, "no_revision")
    if x.view == "compare" and x.base:
        return await compare(u, row, x.base)
    if x.view == "approvals":
        sections = row.document["sections"]
        return dict(
            reviews=await approvals(u, row),
            revision=row.id,
            number=row.number,
            product=p.id,
            previous_revision=row.parent_id,
            required_reviewer=row.document["reviewer"],
            objectives=(sections["discovery"] or {}).get("objectives"),
            selected=(sections["solution"] or {}).get("selected"),
            risks=(sections["solution"] or {}).get("risks"),
            evidence=list(row.document["sources"]),
            previous_approval=row.document["previous_approval"],
        )
    if x.view == "source":
        if not x.source or str(x.source) not in row.document["sources"]:
            raise Failure(404, "not_found")
        cite = row.document["sources"][str(x.source)]
        if cite["kind"] == "message":
            return dict(citation=cite, content=(await u.get(Message, x.source)).content)
        return dict(citation=cite, content=(await get(u, Action, x.source)).observation["data"])
    if x.view == "conflicts":
        return dict(conflicts=await conflicts(u, row))
    if x.view == "document":
        return dict(id=row.id, number=row.number, digest=row.digest, document=row.document)
    if x.view == "markdown":
        return dict(markdown=markdown(row.number, row.digest, row.document))
    if x.view == "requirement":
        req = row.document["sections"]["requirements"].get(x.key)
        if not req:
            raise Failure(404, "not_found")
        return dict(key=x.key, number=row.number, requirement=req)
    if x.view == "plans":
        plans = await u.db.scalars(scoped(u, Plan).where(Plan.revision_id == row.id).limit(8))
        return dict(
            plans=[dict(plan=b.digest, proposal=b.proposal) for b in plans],
            latest_batch=[t.id for t in await batch(u)],
        )
    issued = await tickets(u, row)
    if x.view == "tickets":
        return dict(tickets=issued)
    if x.view == "trace":
        sections = row.document["sections"]
        return dict(
            number=row.number,
            trace=[
                dict(
                    key=k,
                    requirement=r,
                    objective=sections["discovery"]["objectives"][r["objective"]],
                    criteria={
                        c: [t["id"] for t in issued if c in t["work"]["coverage"].get(k, [])]
                        for c in r["criteria"]
                    },
                    sources={i: row.document["sources"][i] for i in r["sources"]},
                )
                for k, r in sections["requirements"].items()
            ],
        )
    if x.view != "handoff":
        raise Failure(422, "invalid_view")
    head = await latest(u)
    info = await status(u, row)
    complete = bool(head and row.id == head.id and info["state"] == "APPROVED" and issued)
    return dict(
        ready=complete,
        status=info,
        current=bool(head and head.id == row.id),
        document=row.document,
        conflicts=await conflicts(u, row),
        decisions=await approvals(u, row),
        tickets=issued,
        next_step="engineering intake"
        if complete
        else "resolve blockers, obtain current approval and confirm plan",
    )


async def inspect(store: Store, x: View) -> Payload:
    async with store.transaction("product_view") as u:
        return await read(u, x)
