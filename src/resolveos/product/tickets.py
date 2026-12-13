"""A validated proposal is separate from authorised, atomic materialisation."""

from uuid import UUID

from resolveos.agent.models import Payload, Run
from resolveos.agent.service import event
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.store import Store, Unit

from .contracts import Proposal, Release, fingerprint
from .governance import approved
from .models import Dependency, Plan, Revision, Ticket
from .repository import current, get, scoped, verify
from .validation import validate_plan


async def propose(u: Unit, r: Run, x: Proposal) -> Payload:
    u.require(Role.ENGINEER, Role.ADMIN)
    row = await current(u, x.number, x.digest)
    approval = await approved(u, row)
    validate_plan(verify(row), x)
    data = x.model_dump(mode="json")
    key = fingerprint([str(approval.id), data])
    plan = await u.db.scalar(scoped(u, Plan).where(Plan.revision_id == row.id, Plan.digest == key))
    if not plan:
        if (
            len(
                (
                    await u.db.scalars(scoped(u, Plan).where(Plan.revision_id == row.id).limit(8))
                ).all()
            )
            >= 8
        ):
            raise Failure(409, "plan_limit")
        plan = await u.insert(
            Plan(**u.keys, revision_id=row.id, decision_id=approval.id, digest=key, proposal=data)
        )
        await event(u, r, "TICKET_PLAN_VALIDATED", number=row.number, plan=key)
    return dict(plan=key, count=len(x.tickets), release="engineering confirmation required")


async def batch(u: Unit, rev: Revision | None = None) -> list[Ticket]:
    sel = scoped(u, Ticket)
    if rev:
        sel = sel.where(Ticket.revision_id == rev.id)
    else:
        last = await u.db.scalar(sel.order_by(Ticket.created_at.desc()).limit(1))
        if not last:
            return []
        sel = sel.where(Ticket.plan_id == last.plan_id)
    return list(await u.db.scalars(sel.order_by(Ticket.key).limit(32)))


async def release(store: Store, x: Release) -> dict[str, UUID]:
    async with store.transaction("issue_tickets", write=True) as u:
        u.require(Role.ENGINEER, Role.ADMIN)
        row = await current(u, x.number, x.digest)
        approval = await approved(u, row)
        plan = await u.db.scalar(
            scoped(u, Plan).where(Plan.revision_id == row.id, Plan.digest == x.plan)
        )
        if (
            not plan
            or plan.decision_id != approval.id
            or fingerprint([str(approval.id), plan.proposal]) != x.plan
        ):
            raise Failure(409, "invalid_plan")
        proposal = Proposal.model_validate(plan.proposal)
        validate_plan(verify(row), proposal)
        existing = await batch(u)
        if existing and existing[0].plan_id == plan.id:
            return {t.key: t.id for t in existing}
        if existing and existing[0].revision_id == row.id:
            raise Failure(409, "already_issued")
        if sorted(x.reconcile) != sorted(t.id for t in existing):
            raise Failure(409, "reconcile_previous_tickets")
        created = {}
        for key in sorted(proposal.tickets):
            item = await u.insert(Ticket(**u.keys, revision_id=row.id, plan_id=plan.id, key=key))
            created[key] = item.id
        for key, work in proposal.tickets.items():
            for dep in work.depends:
                await u.insert(
                    Dependency(
                        **u.keys, plan_id=plan.id, ticket_id=created[key], requires_id=created[dep]
                    )
                )
        run = await get(u, Run, row.run_id)
        await event(
            u,
            run,
            "ENGINEERING_TICKETS_CREATED",
            number=row.number,
            plan=x.plan,
            count=len(created),
            reconciled=[str(i) for i in x.reconcile],
        )
        await u.log("product_tickets")
        await event(u, run, "PRODUCT_HANDOFF_CREATED", number=row.number)
        from resolveos.flow.core import case, record, wake

        if c := await case(u):
            from resolveos.flow.core import STOP
            from resolveos.persistence.issues import fetch

            if (await fetch(u.db, u.access, u.issue)).status in STOP:
                raise Failure(409, "inactive_issue")
            await record(
                u,
                c,
                "WORK_RELEASED",
                "Engineering work issued",
                plan=x.plan,
                previous=[str(i) for i in x.reconcile],
            )
            await wake(u, c)
        return created


async def tickets(u: Unit, row: Revision) -> list[Payload]:
    issued = await batch(u, row)
    if not issued:
        return []
    plan = await get(u, Plan, issued[0].plan_id)
    ids = {t.key: str(t.id) for t in issued}
    specs = plan.proposal["tickets"]
    from resolveos.flow.tracking import work_state

    states = await work_state(u, issued)
    return [
        dict(
            id=ids[t.key],
            key=t.key,
            **states[t.id],
            revision=row.number,
            approval=str(plan.decision_id),
            created=t.created_at.isoformat(),
            work=specs[t.key],
            objectives=sorted(
                {
                    row.document["sections"]["requirements"][k]["objective"]
                    for k in specs[t.key]["coverage"]
                }
            ),
            requires=[ids[k] for k in specs[t.key]["depends"]],
        )
        for t in issued
    ]
