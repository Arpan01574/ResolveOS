"""Authenticated commands. The model registry exposes none of these mutations."""

from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from sqlalchemy import func, select

from resolveos.agent.models import Payload, Run
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.archive import Submission, ingest
from resolveos.memory.contracts import Approval, Kind, Source, State
from resolveos.memory.core import add, from_message
from resolveos.memory.evidence import capture
from resolveos.memory.models import Record
from resolveos.memory.store import Store, Unit
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Message
from resolveos.product.repository import active_role, get, scoped

from .contracts import (
    Attest,
    Command,
    Enroll,
    Feedback,
    Goal,
    InspectDelivery,
    JobControl,
    JobKind,
    Link,
    Manual,
    Promote,
    Receipt,
    Settings,
    TicketAction,
    Transition,
    UseHistory,
    Verify,
)
from .core import (
    STAFF,
    STOP,
    block,
    case,
    enroll,
    notify,
    open_blocks,
    record,
    required,
    resolve,
    responsible,
    wake,
)
from .models import Block, Case, Change, Job, Relation
from .queue import ACTIVE, cancel, clear, enqueue
from .tracking import reconcile, ticket_action
from .validation import deliver, findings, inspect_delivery, target, validate


async def learning(u: Unit, c: Case, decision: Change, summary: str) -> UUID:
    if not await u.version():
        message = await u.db.scalar(u.scoped(Message).where(Message.sequence_number == 1))
        if not message:
            raise Failure(409, "original_missing")
        entry = await from_message(u, message)
        await u.log("init", evidence_id=entry.id)
    attempts = list(
        await u.db.scalars(
            u.scoped(Record)
            .where(Record.kind.in_([Kind.ATTEMPT, Kind.REFLECTION, Kind.HYPOTHESIS]))
            .order_by(Record.created_at.desc())
            .limit(6)
        )
    )
    source = await capture(
        u,
        Source.EVENT,
        str(decision.id),
        f"Resolution cycle {c.cycle} delivery {decision.detail['delivery']}",
        "flow_closure",
    )
    from .models import Delivery, Target

    target_row = await get(u, Target, UUID(decision.detail["target"]))
    receipt = await get(u, Delivery, UUID(decision.detail["delivery"]))
    body = (
        f"Historical {target_row.kind.lower()} resolution for issue {u.issue}, cycle {c.cycle} in {receipt.environment}. "
        f"Observed {target_row.definition['observed'][:150]}. Expected {target_row.definition['expected'][:150]}. "
        f"Requester confirmed. {summary[:380]} Review closure {decision.id} for evidence and limitations."
    )
    item = await add(u, Kind.CANDIDATE, body, source.id)
    await record(
        u,
        c,
        "LEARNING_CANDIDATE",
        "Historical only, awaiting review",
        candidate=str(item.id),
        closure=str(decision.id),
        attempts=[str(a.id) for a in attempts],
    )
    return item.id


async def promote(u: Unit, c: Case, x: Promote) -> Payload:
    u.require(Role.ADMIN)
    row = await u.db.scalar(
        scoped(u, Change).where(
            Change.cycle == c.cycle,
            Change.kind == "LEARNING_CANDIDATE",
            Change.detail["candidate"].as_string() == str(x.candidate),
        )
    )
    if not row or (await fetch(u.db, u.access, u.issue)).status != "CLOSED":
        raise Failure(409, "current_closure_required")
    candidate = await u.get(Record, x.candidate)
    if candidate.kind != Kind.CANDIDATE or candidate.state != State.UNVERIFIED:
        raise Failure(409, "not_candidate")
    data = Submission(
        key="lesson." + x.candidate.hex,
        title="Reviewed historical resolution",
        category="lesson",
        body=candidate.body,
        private=True,
        approval=Approval.APPROVED,
        starts=datetime.now(UTC),
    )
    result = await ingest(u, data, "review", candidate.id)
    candidate.state = State.SUPPORTED
    await u.log("promote", candidate, reason=str(result.id))
    await record(u, c, "PROMOTED", x.reason, candidate=str(x.candidate), document=str(result.id))
    return {"document": result.id}


async def stop(u: Unit, c: Case) -> None:
    for j in await u.db.scalars(scoped(u, Job).where(Job.state.in_(ACTIVE))):
        await cancel(u, j, "issue_stopped")


async def transition(u: Unit, c: Case, x: Transition) -> Payload:
    issue = await fetch(u.db, u.access, u.issue)
    if x.action == "reopen":
        if issue.status != "CLOSED":
            raise Failure(409, "not_closed")
        if u.actor != issue.reported_by:
            await responsible(u, c)
        prior = await u.db.scalar(
            scoped(u, Change).where(Change.cycle == c.cycle, Change.kind == "LEARNING_CANDIDATE")
        )
        if not prior:
            raise Failure(409, "missing_closure")
        # Only invalidate the candidate linked by the prior closure. Never return its private body.
        item = await get(u, Record, UUID(prior.detail["candidate"]))
        item.state = State.DISPUTED
        await u.log("dispute_resolution", item, reason="Issue reopened")
        c.cycle += 1
        await record(u, c, "REOPENED", x.reason, status="REOPENED", previous=prior.detail)
        await wake(u, c)
        await notify(
            u,
            c.owner,
            f"cycle/{c.cycle}",
            "REOPENED",
            "A previous resolution was disputed. Review the earlier investigation.",
        )
        return {"cycle": c.cycle}
    await responsible(u, c)
    if x.action == "close":
        u.require(Role.ADMIN)
        report = await findings(u, c)
        if not report["can_close"]:
            raise Failure(409, "closure_blocked")
        e = await record(
            u,
            c,
            "CLOSURE",
            x.reason,
            status="CLOSED",
            delivery=str(report["delivery"]),
            request=str(report["request"]),
            target=str(report["target"]),
        )
        await stop(u, c)
        return dict(candidate=await learning(u, c, e, x.reason))
    if x.action == "cancel":
        u.require(Role.ADMIN)
        from resolveos.agent.contracts import ACTIVE as RUNNING
        from resolveos.agent.service import cancel_run

        for r in await u.db.scalars(scoped(u, Run).where(Run.status.in_(RUNNING))):
            await cancel_run(u, r.id)
    options = {
        "cancel": "CANCELLED",
        "escalate": "ESCALATED",
        "investigate": "INVESTIGATING",
        "propose": "PROPOSED_RESOLUTION",
    }
    new = options[x.action]
    if issue.status in {"CANCELLED", "CLOSED", new} or (
        issue.status
        in {"DELIVERED", "VALIDATING", "IN_PROGRESS", "AWAITING_APPROVAL", "WAITING_FOR_INPUT"}
        and new not in STOP
    ):
        raise Failure(409, "invalid_transition")
    await record(u, c, "TRANSITION", x.reason, status=new)
    if new in STOP:
        await stop(u, c)
        if new == "ESCALATED":
            from .core import administrator

            await notify(
                u,
                await administrator(u),
                f"escalation/{c.sequence}",
                "ESCALATED",
                "Human intervention is required.",
            )
    else:
        await wake(u, c)
    return dict(status=new)


async def link(u: Unit, c: Case, x: Link) -> None:
    await responsible(u, c)
    if x.kind in ("DUPLICATE", "RECURRENCE"):
        u.require(Role.ADMIN)
    if x.related == u.issue:
        raise Failure(409, "self_link")
    await fetch(u.db, u.access, x.related)
    # Serialize canonical graph changes within this tenant, independent of issue lock order.
    await u.db.execute(select(func.pg_advisory_xact_lock(func.hashtext("canonical/" + str(u.org)))))
    if x.kind == "DUPLICATE":
        cursor: UUID | None = x.related
        seen = {u.issue}
        while cursor:
            if cursor in seen or len(seen) > 100:
                raise Failure(409, "duplicate_cycle")
            seen.add(cursor)
            cursor = await u.db.scalar(
                select(Relation.related).where(
                    Relation.organization_id == u.org,
                    Relation.issue_id == cursor,
                    Relation.kind == "DUPLICATE",
                )
            )
    item = await u.insert(Relation(**u.keys, kind=x.kind, reason=x.reason, related=x.related))
    await record(u, c, "LINKED", x.reason, relationship=str(item.id), kind_of_link=x.kind)
    await wake(u, c)


async def jobs(u: Unit, c: Case, x: JobControl) -> Payload:
    u.require(Role.ADMIN)
    if x.action in {"dispatch", "watch"}:
        r = await get(u, Run, x.ref)
        if x.action == "watch":
            from .remote import authorize

            await authorize(u, r.id)
            j = await enqueue(u, c, "POLL", str(r.id), run=r.id, actor=u.actor)
        else:
            if (
                r.status not in {"CREATED", "RUNNING"}
                or r.actor_id != c.owner
                or "repair" in r.capabilities
            ):
                raise Failure(409, "not_runnable")
            stamp = await u.db.scalar(
                scoped(u, Change).where(
                    Change.kind == "RUN_BOUND", Change.detail["run"].as_string() == str(r.id)
                )
            )
            j = await enqueue(
                u,
                c,
                "RESUME",
                str(r.id),
                run=r.id,
                actor=r.actor_id,
                campaign=stamp.detail["campaign"] if stamp else None,
            )
    else:
        j = await get(u, Job, x.ref)
        if x.action == "cancel_job":
            if j.state in {"PAUSED", "DEAD_LETTER"}:
                clear(j, "CANCELLED", "operator_cancelled")
                for b in await open_blocks(u):
                    if b.key in {f"paused/{j.id}", f"dead/{j.id}"}:
                        await resolve(u, c, b, "Operator disposition")
            elif j.state in ACTIVE:
                await cancel(u, j, "operator_cancelled")
            else:
                raise Failure(409, "job_terminal")
        else:
            if (
                j.cycle != c.cycle
                or j.state not in {"DEAD_LETTER", "PAUSED"}
                or j.error in {"unknown_outcome", "campaign_changed"}
            ):
                raise Failure(409, "unsafe_replay")
            clear(j, "CANCELLED", "replayed")
            for b in await open_blocks(u):
                if b.key in {f"paused/{j.id}", f"dead/{j.id}"}:
                    await resolve(u, c, b, "Explicit recovery")
            j = await enqueue(
                u,
                c,
                cast(JobKind, j.kind),
                "recovery/" + str(j.id),
                run=j.run_id,
                actor=j.actor_id,
                interrupt=j.interrupt_id,
                blocker=j.blocker_id,
                ordinal=j.ordinal,
                campaign=j.campaign,
            )
    await record(
        u, c, "JOB_CONTROL", x.reason, operation=x.action, job=str(j.id), source=str(x.ref)
    )
    return {"job": j.id}


async def execute(store: Store, x: Command) -> Payload:
    async with store.transaction("ownership", write=True) as u:
        issue = await fetch(u.db, u.access, u.issue)
        if isinstance(x, Enroll):
            u.require(Role.ADMIN)
            if x.action == "enroll":
                if await case(u):
                    raise Failure(409, "already_enrolled")
                new = await enroll(u, x.owner, x.reason)
                return {"id": new.id}
            c = await required(u)
            if (
                issue.status in ("CLOSED", "CANCELLED")
                or await active_role(u, x.owner) not in STAFF
            ):
                raise Failure(403, "invalid_owner")
            prior = c.owner
            c.owner = x.owner
            change = await record(
                u, c, "OWNER_ASSIGNED", x.reason, previous=str(prior), owner=str(x.owner)
            )
            await notify(u, x.owner, str(change.id), "ASSIGNED", "You now own this issue.")
            await reconcile(u, c, Settings())
            await wake(u, c)
            return dict(owner=c.owner)
        c = await required(u)
        if isinstance(x, Promote):
            return await promote(u, c, x)
        if isinstance(x, Transition):
            return await transition(u, c, x)
        if issue.status in STOP:
            raise Failure(409, "inactive_issue")
        if isinstance(x, UseHistory):
            from .history import grant

            return await grant(u, c, x)
        if isinstance(x, JobControl):
            return await jobs(u, c, x)
        if isinstance(x, Goal):
            t = await target(u, c, x)
            return {"target": t.id, "number": t.number}
        if isinstance(x, (Receipt, Attest)):
            return await deliver(u, c, x)
        if isinstance(x, InspectDelivery):
            return await inspect_delivery(u, c, x)
        if isinstance(x, (Verify, Feedback)):
            return await validate(u, c, x)
        if isinstance(x, TicketAction):
            await ticket_action(u, c, x)
        elif isinstance(x, Manual):
            await responsible(u, c)
            if x.action == "block":
                if x.ticket:
                    from resolveos.product.models import Ticket

                    await get(u, Ticket, x.ticket)
                b = await block(
                    u,
                    c,
                    "MANUAL",
                    "manual/" + str(x.ticket or "issue"),
                    x.reason,
                    c.owner,
                    x.ticket,
                )
                await reconcile(u, c, Settings())
                return {"blocker": b.id}
            if not x.blocker:
                raise Failure(422, "blocker_required")
            b = await get(u, Block, x.blocker)
            if b.category != "MANUAL" or b.resolved:
                raise Failure(409, "not_manual")
            await resolve(u, c, b, x.reason)
            await reconcile(u, c, Settings())
        elif isinstance(x, Link):
            await link(u, c, x)
        return {"status": issue.status}
