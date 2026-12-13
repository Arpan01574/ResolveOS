"""Derive blockers from current work. Manual and evidence gates have separate lifetimes."""

from uuid import UUID

from resolveos.agent.contracts import ACTIVE as AGENT_ACTIVE
from resolveos.agent.models import Interrupt, Payload, Run
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.product.governance import approved
from resolveos.product.models import Dependency, Review, Ticket
from resolveos.product.repository import active_role, authority, get, latest, scoped
from resolveos.product.tickets import batch

from .contracts import Settings, TicketAction
from .core import (
    STAFF,
    STOP,
    administrator,
    block,
    case,
    notify,
    open_blocks,
    record,
    resolve,
    responsible,
    wake,
)
from .models import Block, Case, Change, Job, Relation, Work
from .queue import enqueue

type Need = tuple[str, str, UUID | None, UUID | None]


async def work(u: Unit, origin: Ticket) -> Work:
    item = await u.db.scalar(scoped(u, Work).where(Work.ticket_id == origin.id))
    if item:
        return item
    return await u.insert(Work(**u.keys, ticket_id=origin.id))


async def work_state(u: Unit, tickets: list[Ticket]) -> dict[UUID, Payload]:
    ids = [t.id for t in tickets]
    states = {
        w.ticket_id: w for w in await u.db.scalars(scoped(u, Work).where(Work.ticket_id.in_(ids)))
    }
    blocks = list(
        await u.db.scalars(
            scoped(u, Block).where(Block.ticket_id.in_(ids), Block.resolved.is_(None))
        )
    )
    out = {}
    for t in tickets:
        w = states.get(t.id)
        pending = [str(b.id) for b in blocks if b.ticket_id == t.id]
        state = w.state if w else t.status
        out[t.id] = dict(
            status="BLOCKED"
            if pending and state not in {"DONE", "CANCELLED", "SUPERSEDED"}
            else state,
            reported=state,
            assignee=str(w.owner) if w and w.owner else None,
            version=w.version if w else 0,
            blockers=pending,
        )
    return out


async def dependencies(u: Unit, t: Ticket) -> list[UUID]:
    deps = list(
        await u.db.scalars(
            scoped(u, Dependency)
            .where(Dependency.ticket_id == t.id, Dependency.plan_id == t.plan_id)
            .with_only_columns(Dependency.requires_id)
        )
    )
    done = set(
        await u.db.scalars(
            scoped(u, Work)
            .where(Work.ticket_id.in_(deps), Work.state == "DONE")
            .with_only_columns(Work.ticket_id)
        )
    )
    return sorted(set(deps) - done)


async def current_plan(u: Unit, t: Ticket) -> bool:
    row = await latest(u)
    if not row or row.id != t.revision_id:
        return False
    try:
        await approved(u, row)
    except Failure as exc:
        if exc.code in ("approval_required", "obsolete_approval", "reviewer_required"):
            return False
        raise
    return True


async def ticket_action(u: Unit, c: Case, x: TicketAction) -> None:
    u.require(*STAFF)
    t = await get(u, Ticket, x.ticket)
    w = await work(u, t)
    if x.expected != w.version:
        raise Failure(409, "stale_ticket")
    if u.access.role != Role.ADMIN and u.actor not in (c.owner, w.owner):
        raise Failure(403, "forbidden")
    if x.action in ("assign", "supersede", "cancel_ticket", "restart"):
        await responsible(u, c)
    if x.action not in ("supersede", "cancel_ticket") and not await current_plan(u, t):
        raise Failure(409, "obsolete_ticket")
    prior = w.state
    prev_owner = w.owner
    if x.action == "assign":
        if (
            not x.owner
            or await active_role(u, x.owner) not in STAFF
            or prior in {"CANCELLED", "SUPERSEDED", "DONE"}
        ):
            raise Failure(403, "invalid_ticket_owner")
        w.owner = x.owner
    elif x.action in ("cancel_ticket", "supersede"):
        if prior in ("CANCELLED", "SUPERSEDED"):
            raise Failure(409, "inactive_ticket")
        if x.action == "supersede" and await current_plan(u, t):
            raise Failure(409, "current_ticket")
        w.state = "CANCELLED" if x.action == "cancel_ticket" else "SUPERSEDED"
    elif x.action == "restart" and prior == "DONE":
        w.state = "IN_PROGRESS"
    else:
        transitions = {
            ("OPEN", "begin"): "IN_PROGRESS",
            ("READY", "begin"): "IN_PROGRESS",
            ("IN_PROGRESS", "review"): "IN_REVIEW",
            ("IN_REVIEW", "complete"): "DONE",
            ("IN_PROGRESS", "progress"): "IN_PROGRESS",
            ("IN_REVIEW", "begin"): "IN_PROGRESS",
        }
        nxt = transitions.get((prior, x.action))
        if not nxt or not w.owner or await active_role(u, w.owner) not in STAFF:
            raise Failure(409, "invalid_ticket_transition")
        if await dependencies(u, t) or any(
            b.ticket_id == t.id and b.category == "MANUAL" for b in await open_blocks(u)
        ):
            raise Failure(409, "ticket_blocked")
        w.state = nxt
    w.version += 1
    e = await record(
        u,
        c,
        "TICKET_UPDATED",
        x.reason,
        ticket=str(t.id),
        operation=x.action,
        previous=prior,
        state=w.state,
        owner=str(w.owner) if w.owner else None,
        previous_owner=str(prev_owner) if prev_owner else None,
        version=w.version,
    )
    await notify(u, w.owner, str(e.id), "TICKET_UPDATED", "Your assigned ticket was updated.")
    await reconcile(u, c, Settings())


async def pending_need(u: Unit, c: Case, i: Interrupt) -> Need | None:
    issue = await fetch(u.db, u.access, u.issue)
    if i.category == "CLARIFICATION":
        r = await get(u, Run, i.run_id)
        from resolveos.agent.intake import disclosed

        recipient = (
            issue.reported_by
            if "product" in r.capabilities or await disclosed(u, i)
            else r.actor_id
        )
        if not await active_role(u, recipient):
            return None
        return ("MISSING_INFORMATION", "A clarification is pending.", recipient, None)
    recipient = i.actor_id
    if i.version != issue.version or i.memory_version != await u.version():
        return None
    if i.category == "PATCH":
        from resolveos.engineering.publication import find
        from resolveos.engineering.review import fingerprint, material

        try:
            r, investigation, pub = await find(u, i.run_id)
            _, _, data = await material(u, r, investigation)
            if (
                pub.interrupt_id != i.id
                or pub.binding != i.binding
                or fingerprint(data) != pub.binding
            ):
                return None
        except Failure:
            return None
    if i.category == "PRD":
        review = await u.db.scalar(scoped(u, Review).where(Review.interrupt_id == i.id))
        row = await latest(u)
        if not review or not row or row.id != review.revision_id or row.digest != review.digest:
            return None
        try:
            m = await authority(u, review.mandate_id)
        except Failure:
            return None
        recipient = m.reviewer or recipient
        from resolveos.product.revisions import assess

        if not (await assess(u, row)).ready:
            return None
    elif await active_role(u, recipient) not in STAFF:
        return None
    return ("PENDING_APPROVAL", "A current review is pending.", recipient, None)


async def derive(u: Unit, c: Case) -> dict[str, Need]:
    needs: dict[str, Need] = {}
    if not c.owner or await active_role(u, c.owner) not in STAFF:
        needs["owner"] = (
            "UNASSIGNED_OWNER",
            "An active owner is required.",
            await administrator(u),
            None,
        )
    from resolveos.memory.models import Conflict

    for conflict in await u.db.scalars(u.scoped(Conflict).where(Conflict.resolution.is_(None))):
        needs["conflict/" + str(conflict.id)] = (
            "UNRESOLVED_CONFLICT",
            "Review the conflicting evidence.",
            c.owner,
            None,
        )
    for item in await u.db.scalars(scoped(u, Interrupt).where(Interrupt.status == "PENDING")):
        need = await pending_need(u, c, item)
        needs["interrupt/" + str(item.id)] = need or (
            "PERMISSION_REQUIRED",
            "Review stale or unavailable.",
            c.owner,
            None,
        )
    tickets = await batch(u)
    active = bool(tickets and await current_plan(u, tickets[0]))
    all_done = active
    for t in tickets:
        w = await work(u, t)
        if not active:
            needs["scope/" + str(t.id)] = (
                "RECONCILE",
                "Reconcile the ticket with current requirements.",
                c.owner,
                t.id,
            )
            continue
        if w.state != "DONE":
            all_done = False
        if w.state in ("SUPERSEDED", "CANCELLED"):
            needs["scope/" + str(t.id)] = ("RECONCILE", "Required ticket inactive.", c.owner, t.id)
            continue
        if w.state != "DONE" and (not w.owner or await active_role(u, w.owner) not in STAFF):
            needs["assign/" + str(t.id)] = (
                "TICKET_OWNER",
                "An active engineer is needed.",
                c.owner,
                t.id,
            )
        for dep in await dependencies(u, t):
            needs[f"dependency/{t.id}/{dep}"] = (
                "TICKET_DEPENDENCY",
                f"Unfinished prerequisite {dep}",
                w.owner or c.owner,
                t.id,
            )
    issue = await fetch(u.db, u.access, u.issue)
    if all_done and issue.status not in ("DELIVERED", "VALIDATING"):
        needs["delivery"] = ("DELIVERY", "Delivery evidence needed.", c.owner, None)
    for j in await u.db.scalars(
        scoped(u, Job).where(Job.state.in_(("DEAD_LETTER", "PAUSED")), Job.cycle == c.cycle)
    ):
        prefix = "dead/" if j.state == "DEAD_LETTER" else "paused/"
        category = (
            "CAMPAIGN_REQUIRED"
            if (j.error or "").startswith(("campaign_", "provider_unavailable"))
            else "JOB_FAILED"
        )
        needs[prefix + str(j.id)] = (
            category,
            "Operator intervention required.",
            await administrator(u),
            None,
        )
    return needs


async def reconcile(u: Unit, c: Case, cfg: Settings) -> None:
    issue = await fetch(u.db, u.access, u.issue)
    if issue.status in STOP:
        return
    needs = await derive(u, c)
    if issue.status in ("DELIVERED", "VALIDATING"):
        from .validation import delivery, head, proof, valid_target

        t = await head(u, c)
        d = await delivery(u, t) if t else None
        try:
            if not t or not d:
                raise Failure(409, "delivery_required")
            await valid_target(u, c, t)
            await proof(u, t, d.proof, d.environment, d.artifact, "delivery")
        except Failure as exc:
            if exc.status >= 500:
                raise
            for pending_block in await open_blocks(u):
                if pending_block.category in {"VALIDATION", "MEASUREMENT"}:
                    await resolve(u, c, pending_block, "Evidence no longer current")
            await block(
                u, c, "VALIDATION_FAILED", "obsolete", "Delivery needs fresh evidence.", c.owner
            )
            await record(u, c, "INVALIDATED", exc.code, status="BLOCKED")
    for b in await open_blocks(u):
        if (
            b.category
            in {
                "TICKET_DEPENDENCY",
                "RECONCILE",
                "TICKET_OWNER",
                "DELIVERY",
                "UNASSIGNED_OWNER",
                "PENDING_APPROVAL",
                "MISSING_INFORMATION",
                "PERMISSION_REQUIRED",
                "JOB_FAILED",
                "CAMPAIGN_REQUIRED",
                "UNRESOLVED_CONFLICT",
            }
            and b.key not in needs
        ):
            await resolve(u, c, b, "Underlying state changed")
    for k, (category, reason, who, ticket) in needs.items():
        await block(u, c, category, k, reason, who, ticket, cfg=cfg)
    blockers = {b.category for b in await open_blocks(u)}
    status = issue.status
    if status not in ("DELIVERED", "VALIDATING"):
        if "MISSING_INFORMATION" in blockers:
            status = "WAITING_FOR_INPUT"
        elif "PENDING_APPROVAL" in blockers:
            status = "AWAITING_APPROVAL"
        elif blockers - {"TICKET_DEPENDENCY", "TICKET_OWNER", "DELIVERY"}:
            status = "BLOCKED"
        elif await batch(u):
            status = "IN_PROGRESS"
        elif await u.db.scalar(scoped(u, Run).where(Run.status.in_(AGENT_ACTIVE))):
            status = "INVESTIGATING"
        elif status in ("BLOCKED", "WAITING_FOR_INPUT", "AWAITING_APPROVAL"):
            status = "INVESTIGATING"
    if status != issue.status:
        await record(u, c, "TRACKED", "Current dependencies and decisions", status=status)
    # A canonical result is a prompt to check this report, never a propagated closure.
    from sqlalchemy import select

    from resolveos.persistence.models import Issue

    for rel in await u.db.scalars(scoped(u, Relation).where(Relation.kind == "DUPLICATE")):
        canonical = await u.db.scalar(
            select(Issue).where(Issue.organization_id == u.org, Issue.id == rel.related)
        )
        if canonical and canonical.status == "CLOSED":
            await notify(
                u,
                issue.reported_by,
                f"related/{rel.id}/{c.cycle}",
                "RELATED",
                "Related work was reviewed. Your report still needs separate validation.",
            )


async def worker_managed(u: Unit, r: Run) -> bool:
    from resolveos.agent.intake import stamp

    return bool(await stamp(u, r.id))


async def changed(u: Unit, r: Run, interrupt: Interrupt | None = None) -> bool:
    c = await case(u)
    if not c:
        return False
    if (await fetch(u.db, u.access, u.issue)).status in STOP:
        return True
    if (
        interrupt
        and ("repair" not in r.capabilities or await worker_managed(u, r))
        and r.status == "RUNNING"
        and interrupt.status not in {"CANCELLED", "PENDING", "STALE"}
    ):
        # Use the immutable campaign stamp from run creation, never the respondent's settings.
        stamp = await u.db.scalar(
            scoped(u, Change).where(
                Change.kind == "RUN_BOUND", Change.detail["run"].as_string() == str(r.id)
            )
        )
        await enqueue(
            u,
            c,
            "RESUME",
            str(interrupt.id),
            run=r.id,
            interrupt=interrupt.id,
            actor=r.actor_id,
            campaign=stamp.detail.get("campaign") if stamp else None,
        )
    await record(u, c, "RUN_CHANGED", "Recheck run state", run=str(r.id))
    await wake(u, c)
    return True
