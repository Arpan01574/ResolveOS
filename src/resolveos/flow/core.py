"""Lifecycle writes share the scoped issue lock and a separate event sequence."""

from typing import Any
from uuid import UUID

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Membership, User
from resolveos.product.repository import active_role, scoped

from .contracts import Settings
from .models import Block, Case, Change, Job, Notice
from .queue import ACTIVE, cancel, clock, enqueue

STAFF = (Role.ADMIN, Role.ENGINEER)
STOP = {"CLOSED", "CANCELLED", "ESCALATED"}
MESSAGES = {
    "NEW": "Your issue is recorded.",
    "INVESTIGATING": "The issue is being investigated.",
    "WAITING_FOR_INPUT": "More information is needed before work can continue.",
    "AWAITING_APPROVAL": "A proposal is awaiting human review.",
    "PROPOSED_RESOLUTION": "A resolution was proposed. Delivery has not been confirmed.",
    "BLOCKED": "An unresolved condition is preventing progress.",
    "IN_PROGRESS": "Implementation work is being tracked.",
    "DELIVERED": "Delivery evidence was recorded. Validation is still required.",
    "VALIDATING": "Delivery is being checked against the original request.",
    "CLOSED": "The confirmed resolution was closed.",
    "REOPENED": "The issue has reopened for further investigation.",
    "ESCALATED": "The issue requires a human decision.",
    "CANCELLED": "An administrator cancelled further work.",
}


async def case(u: Unit) -> Case | None:
    row: Case | None = await u.db.scalar(scoped(u, Case))
    return row


async def required(u: Unit) -> Case:
    c = await case(u)
    if not c:
        raise Failure(404, "not_enrolled")
    return c


async def administrator(u: Unit) -> UUID | None:
    admin: UUID | None = await u.db.scalar(
        select(Membership.user_id)
        .join(User, Membership.user_id == User.id)
        .where(
            Membership.organization_id == u.org,
            Membership.is_active,
            Membership.role == Role.ADMIN,
            User.is_active,
        )
        .order_by(Membership.user_id)
        .limit(1)
    )
    return admin


async def notify(
    u: Unit, recipient: UUID | None, key: str, category: str, message: str
) -> UUID | None:
    if not recipient:
        return None
    role = await active_role(u, recipient)
    issue = await fetch(u.db, u.access, u.issue)
    if not role or (role == Role.REQUESTER and issue.reported_by != recipient):
        return None
    prior = await u.db.scalar(
        scoped(u, Notice).where(Notice.recipient == recipient, Notice.key == key)
    )
    if prior:
        return prior.id
    item = await u.insert(
        Notice(**u.keys, recipient=recipient, key=key, category=category, message=message)
    )
    return item.id


async def record(
    u: Unit, c: Case, kind: str, reason: str, *, status: str | None = None, **detail: Any
) -> Change:
    issue = await fetch(u.db, u.access, u.issue)
    before = issue.status
    after = status or before
    if after != before and (
        after not in MESSAGES
        or before == "CANCELLED"
        or before == "CLOSED"
        and after != "REOPENED"
        or after == "CLOSED"
        and (before != "VALIDATING" or kind != "CLOSURE")
        or after == "REOPENED"
        and before != "CLOSED"
        or before == "ESCALATED"
        and after not in ("INVESTIGATING", "CANCELLED")
    ):
        raise Failure(409, "invalid_transition")
    c.sequence += 1
    await u.db.flush([c])
    item = await u.insert(
        Change(
            **u.keys,
            sequence=c.sequence,
            cycle=c.cycle,
            version=issue.version,
            kind=kind,
            before=before,
            after=after,
            reason=reason,
            detail=detail,
            job_id=UUID(u.metrics["flow_job"]) if "flow_job" in u.metrics else None,
        )
    )
    u.metrics.update(transition=kind, prior=before, current=after)
    if before != after:
        await u.db.refresh(issue, ["status", "updated_at"])
        if issue.status != after:
            raise Failure(409, "projection_failed")
        await notify(u, issue.reported_by, str(item.id), after, MESSAGES[after])
    return item


async def wake(u: Unit, c: Case, *, delay: int = 0, cfg: Settings | None = None) -> None:
    actor = (
        c.owner if c.owner and await active_role(u, c.owner) in STAFF else await administrator(u)
    )
    if not actor:
        return
    pending = await u.db.scalar(
        scoped(u, Job)
        .where(Job.kind == "TRACK", Job.cycle == c.cycle, Job.state == "PENDING")
        .order_by(Job.due)
        .limit(1)
        .with_for_update()
    )
    if pending and pending.actor_id != actor:
        await cancel(u, pending, "ownership_changed")
        pending = None
    if pending:
        if not delay:
            pending.due = await clock(u.db)
        return
    key = str(u.metrics.get("flow_job") or f"event-{c.sequence}")
    await enqueue(u, c, "TRACK", key, delay=delay, cfg=cfg, actor=actor)


async def enroll(u: Unit, owner: UUID | None, reason: str) -> Case:
    if owner:
        u.require(Role.ADMIN)
        if await active_role(u, owner) not in STAFF:
            raise Failure(403, "invalid_owner")
    c = await u.insert(Case(**u.keys, owner=owner))
    await record(u, c, "ENROLLED", reason, owner=str(owner) if owner else None)
    if owner:
        await notify(u, owner, str(c.id), "ASSIGNED", "You are accountable for this issue.")
    else:
        await block(
            u, c, "UNASSIGNED_OWNER", "owner", "An issue owner is needed.", await administrator(u)
        )
    await wake(u, c)
    return c


async def responsible(u: Unit, c: Case) -> None:
    u.require(*STAFF)
    if u.access.role != Role.ADMIN and c.owner != u.actor:
        raise Failure(403, "owner_required")


async def block(
    u: Unit,
    c: Case,
    category: str,
    key: str,
    reason: str,
    recipient: UUID | None,
    ticket: UUID | None = None,
    *,
    cfg: Settings | None = None,
) -> Block:
    existing = await u.db.scalar(scoped(u, Block).where(Block.key == key, Block.resolved.is_(None)))
    if existing and existing.responsible == recipient and existing.category == category:
        return existing
    if existing:
        await resolve(u, c, existing, "Responsibility changed")
    item = await u.insert(
        Block(
            **u.keys,
            key=key,
            category=category,
            reason=reason,
            responsible=recipient,
            ticket_id=ticket,
        )
    )
    await record(u, c, "BLOCKER_DETECTED", category, blocker=str(item.id), key=key)
    await notify(u, recipient, str(item.id), category, notice_text(category))
    await remind(u, c, item, 1, cfg or Settings())
    return item


def notice_text(category: str) -> str:
    return {
        "TICKET_OWNER": "A ticket needs an active assignee.",
        "UNRESOLVED_CONFLICT": "Conflicting requirements need review.",
        "PENDING_APPROVAL": "A review needs your decision. Open the current review request.",
        "MISSING_INFORMATION": "A clarification is pending on your issue.",
        "VALIDATION": "Please confirm whether the delivery addresses your original request.",
        "TICKET_DEPENDENCY": "Work is waiting for a prerequisite ticket.",
        "UNASSIGNED_OWNER": "An issue needs an accountable owner.",
        "PERMISSION_REQUIRED": "A responsible member is unavailable. Review assignment.",
        "CAMPAIGN_REQUIRED": "Automated investigation is paused. New provider authorization is required.",
        "RECONCILE": "Approved scope changed. Review the affected ticket batch.",
        "DELIVERY": "Completion has been reported. Delivery evidence is still required.",
        "JOB_FAILED": "A background operation needs operator review.",
        "MEASUREMENT": "Outcome measurement is still pending.",
    }.get(category, "A blocker needs attention. Review the issue.")


async def remind(u: Unit, c: Case, b: Block, ordinal: int, cfg: Settings) -> None:
    if (
        b.responsible
        and ordinal <= cfg.maximum
        and b.category not in {"CAMPAIGN_REQUIRED", "JOB_FAILED"}
    ):
        delay = (
            cfg.validation_reminder if b.category in {"MEASUREMENT", "VALIDATION"} else cfg.reminder
        )
        await enqueue(
            u,
            c,
            "REMIND",
            f"{b.id}/{ordinal}",
            blocker=b.id,
            ordinal=ordinal,
            delay=delay,
            cfg=cfg,
            actor=c.owner or b.responsible,
        )


async def resolve(u: Unit, c: Case, b: Block, reason: str) -> None:
    if b.resolved:
        return
    b.resolved = await clock(u.db)
    b.resolution = reason
    for j in await u.db.scalars(
        scoped(u, Job).where(Job.blocker_id == b.id, Job.state.in_(ACTIVE))
    ):
        if str(j.id) != u.metrics.get("flow_job"):
            await cancel(u, j, "condition_cleared")
    await record(u, c, "BLOCKER_RESOLVED", reason, blocker=str(b.id))
    if b.category == "TICKET_DEPENDENCY":
        await notify(
            u, b.responsible, f"clear/{b.id}", "UNBLOCKED", "A ticket dependency has cleared."
        )


async def open_blocks(u: Unit) -> list[Block]:
    return list(
        await u.db.scalars(
            scoped(u, Block).where(Block.resolved.is_(None)).order_by(Block.created_at)
        )
    )
