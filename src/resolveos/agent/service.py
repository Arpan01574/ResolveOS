"""Authoritative execution lifecycle. Every journal mutation holds the scoped issue lock."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Numeric, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from resolveos.auth.permissions import Permission
from resolveos.core.admission import admit
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.engineering.contracts import Objective
from resolveos.engineering.registry import enroll
from resolveos.flow.models import Job
from resolveos.memory.contracts import Kind, Source, safe
from resolveos.memory.core import from_message
from resolveos.memory.evidence import capture
from resolveos.memory.manager import MemoryManager
from resolveos.memory.models import Record
from resolveos.memory.store import Store, Unit
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Message
from resolveos.services.issues import reply

from .contracts import ACTIVE, Answer, Limits, Spend
from .intake import Plan as IntakePlan
from .intake import disclosed, plan, schedule
from .models import Action, Interrupt, Payload, Progress, Run
from .tools import INTERNAL, PUBLIC, Scope


def now() -> datetime:
    return datetime.now(UTC)


def capacity_window_open(run: Run, marker: Payload) -> bool:
    """Owner confirmation cannot extend the original worker start window."""
    delay = marker.get("defer_seconds", 0)
    if run.waiting_since is None or type(delay) not in (int, float):
        return False
    return now() <= run.waiting_since + timedelta(seconds=600 + min(86401, max(0, delay)))


async def get_run(u: Unit, rid: UUID, *, admin_cancel: bool = False) -> Run:
    run = await u.db.scalar(
        select(Run).where(Run.organization_id == u.org, Run.issue_id == u.issue, Run.id == rid)
    )
    if not run:
        raise Failure(404, "not_found")
    if admin_cancel and u.access.role == Role.ADMIN:
        return run
    if run.actor_id != u.actor:
        raise Failure(404, "not_found")
    if INTERNAL.intersection(run.capabilities):
        u.access.require(Permission.ISSUE_AUDIT_READ)
    return run


async def event(u: Unit, r: Run, kind: str, /, **detail: Any) -> None:
    seq = await u.db.scalar(
        select(func.max(Progress.sequence)).where(
            Progress.organization_id == u.org, Progress.issue_id == u.issue, Progress.run_id == r.id
        )
    )
    await u.insert(
        Progress(**u.keys, run_id=r.id, sequence=(seq or 0) + 1, kind=kind, detail=detail)
    )
    if kind in (
        "ASSISTANT_MESSAGE",
        "PRD_APPROVAL_REQUESTED",
        "PRD_REVISION_CREATED",
        "PRODUCT_AUTHORITY_CHANGED",
        "PUBLICATION_OBSERVED",
    ):
        from resolveos.flow.tracking import changed

        await changed(u, r)


async def end(u: Unit, r: Run, status: str, reason: str, **result: Any) -> None:
    r.status = status
    r.conclusion = dict(reason=reason, **result)
    await event(u, r, status, reason=reason)
    from resolveos.flow.tracking import changed

    await changed(u, r)


async def actions(u: Unit, r: Run) -> list[Action]:
    return list(
        await u.db.scalars(
            select(Action)
            .where(
                Action.organization_id == u.org, Action.issue_id == u.issue, Action.run_id == r.id
            )
            .order_by(Action.step)
            .limit(24)
        )
    )


async def run_progress(u: Unit, r: Run, pending_input: bool) -> Payload:
    """Report persisted steps independently of retries, model spend and acceptance."""
    # Project only journal metadata. Never return tool inputs or result bodies here.
    rows = (
        await u.db.execute(
            select(
                Action.step,
                Action.status,
                Action.decision["action"]["kind"].as_string(),
                Action.decision["action"]["tool"].as_string(),
                Action.usage["source_action"].as_string(),
            )
            .where(
                Action.organization_id == u.org, Action.issue_id == u.issue, Action.run_id == r.id
            )
            .order_by(Action.step)
        )
    ).all()
    saved = [row for row in rows if row[1] == "SUCCEEDED"]
    last = saved[-1] if saved else None
    wait = r.conclusion.get("capacity_wait") if r.status == "RUNNING" else None
    result: Payload = dict(
        last_step=rows[-1][0] if rows else 0,
        completed_steps=len(saved),
        last_success=dict(step=last[0], kind=last[2], tool=last[3]) if last else None,
        failed_steps=sum(
            row[1] in {"FAILED", "REJECTED", "TIMED_OUT", "INFRASTRUCTURE_ERROR", "UNKNOWN_OUTCOME"}
            for row in rows
        ),
        successful_tools=sum(row[2] == "CALL_TOOL" for row in saved),
        reused_proposals=sum(row[4] is not None for row in saved),
        calls=r.spend["calls"],
        tools=r.spend["tools"],
        remaining_calls=max(0, r.limits["calls"] - r.spend["calls"]),
        deadline=r.deadline.isoformat() if not pending_input and not wait else None,
    )
    if wait:
        job = await u.db.scalar(
            select(Job)
            .where(
                Job.organization_id == u.org,
                Job.issue_id == u.issue,
                Job.run_id == r.id,
                Job.actor_id == r.actor_id,
                Job.kind == "RESUME",
                Job.campaign == wait.get("campaign"),
                Job.state.in_(("RUNNING", "RETRY", "PAUSED", "DEAD_LETTER")),
            )
            .order_by(Job.due.desc())
            .limit(1)
        )
        automatic = bool(
            job
            and job.state == "RETRY"
            and job.error == "capacity_wait"
            and job.generation < job.max_attempts
            and capacity_window_open(r, wait)
        )
        result["waiting"] = dict(
            step=wait.get("step"),
            reason=wait.get("reason"),
            phase=wait.get("phase"),
            required=wait.get("required"),
            state=job.state if job else None,
            next_check=job.due.isoformat() if job and automatic else None,
        )
    return result


async def pending(u: Unit, r: Run) -> Interrupt | None:
    row: Interrupt | None = await u.db.scalar(
        select(Interrupt).where(
            Interrupt.organization_id == u.org,
            Interrupt.issue_id == u.issue,
            Interrupt.run_id == r.id,
            Interrupt.status == "PENDING",
        )
    )
    return row


async def bound(u: Unit, r: Run, crm_org: UUID | None) -> Scope:
    # Savepoints allow existing memory services to commit atomically with the action.
    sessions = async_sessionmaker(
        await u.db.connection(), expire_on_commit=False, join_transaction_mode="create_savepoint"
    )
    manager = MemoryManager(Store(sessions, u.org, u.actor, u.issue))
    items = await u.db.scalars(
        select(Progress.detail)
        .where(
            Progress.organization_id == u.org,
            Progress.issue_id == u.issue,
            Progress.actor_id == u.actor,
            Progress.kind == "CLASSIFICATION",
        )
        .order_by(Progress.created_at.desc())
        .limit(8)
    )
    return Scope(u, manager, set(r.capabilities), crm_org, list(items), r.id)


async def total(u: Unit) -> Payload:
    keys = ("calls", "tools", "input_tokens", "output_tokens", "reflections", "retries")
    expr = [func.coalesce(func.sum(Run.spend[k].as_integer()), 0).label(k) for k in keys]
    reserved = Run.spend["reserved_usd"].as_string().cast(Numeric)
    expr.extend(
        [
            func.sum(reserved).label("reserved_usd"),
            func.count()
            .filter(Run.spend["calls"].as_integer() > 0, reserved.is_(None))
            .label("unpriced_runs"),
        ]
    )
    row = (
        await u.db.execute(
            select(*expr).where(Run.organization_id == u.org, Run.issue_id == u.issue)
        )
    ).one()
    return dict(row._mapping)


class Lifecycle:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def create(
        self,
        model: str,
        limits: Limits,
        delegated: set[str] | None = None,
        *,
        engineering: Objective | None = None,
        product: bool = False,
        campaign: str | None = None,
        dispatch: IntakePlan | None = None,
        generation: str | None = None,
    ) -> UUID:
        async with self.store.transaction("run_start", write=True) as u:
            from resolveos.flow.core import STOP

            if (await fetch(u.db, u.access, u.issue)).status in STOP:
                raise Failure(409, "inactive_issue")
            from resolveos.flow.contracts import Settings

            if dispatch and dispatch.checkpoint:
                from .unsent import retire_expired

                if not campaign or product or engineering or dispatch != await plan(u, Settings()):
                    raise Failure(409, "stale_dispatch")
                await retire_expired(u, dispatch)
            if await u.db.scalar(
                select(Run.id).where(
                    Run.organization_id == u.org, Run.issue_id == u.issue, Run.status.in_(ACTIVE)
                )
            ):
                raise Failure(409, "active_run")
            if dispatch:
                from .gateway import Config

                retry = dispatch.stage == "engineering" and dispatch.retry_of is not None
                repair = Config().options.repair_link if retry else None
                if (
                    not campaign
                    or (not dispatch.checkpoint and dispatch != await plan(u, Settings(), repair))
                    or product != (dispatch.stage == "product")
                    or bool(engineering) != (dispatch.stage == "engineering")
                    or (engineering and engineering.profile != dispatch.profile)
                ):
                    raise Failure(409, "stale_dispatch")
            await admit(
                u.db,
                u.org,
                "run",
                select(func.count())
                .select_from(Run)
                .where(Run.organization_id == u.org, Run.status.in_(ACTIVE)),
                Settings().active_runs,
            )
            caps = PUBLIC | INTERNAL if u.access.allows(Permission.ISSUE_AUDIT_READ) else PUBLIC
            if product:
                u.require(Role.ADMIN, Role.ENGINEER)
                if engineering or delegated is not None:
                    raise Failure(403, "unsupported_product_profile")
                caps = caps | {"product"}
            if engineering:
                u.require(Role.ENGINEER, Role.ADMIN)
                if delegated is not None:
                    raise Failure(403, "unsupported_repair_profile")
                caps = caps | {"repair"}
            if delegated is not None:
                caps = caps & delegated
            if (await total(u))["calls"] >= 100:
                raise Failure(409, "issue_budget")
            report = await u.db.scalar(u.scoped(Message).where(Message.sequence_number == 1))
            if report is None:
                raise Failure(409, "missing_objective")
            r = await u.insert(
                Run(
                    **u.keys,
                    objective=safe(report.content)[:1200],
                    capabilities=sorted(caps),
                    limits=limits.model_dump(mode="json"),
                    spend=Spend().model_dump(mode="json"),
                    model=model,
                    deadline=now() + timedelta(seconds=limits.seconds),
                )
            )
            context = await bound(u, r, None)
            if engineering:
                await enroll(u, r.id, engineering)
                await event(u, r, "ENGINEERING_ENROLLED", profile=engineering.profile)
            await context.memory.core.initialize()
            if product:
                from resolveos.product.models import Product
                from resolveos.product.repository import scoped

                investigation = await u.db.scalar(scoped(u, Product))
                if not investigation:
                    investigation = await u.insert(Product(**u.keys, run_id=r.id))
                await event(u, r, "PRODUCT_DISCOVERY_STARTED", product=str(investigation.id))
            await event(u, r, "RUN_STARTED")
            if campaign:
                from resolveos.flow.core import case, record

                if c := await case(u):
                    await record(
                        u, c, "RUN_BOUND", "Authorized run", run=str(r.id), campaign=campaign
                    )
                if dispatch:
                    await schedule(u, r, dispatch, campaign, generation)
            return r.id

    async def inspect(self, rid: UUID) -> Payload:
        async with self.store.transaction("inspect_run") as u:
            r = await get_run(u, rid)
            p = await pending(u, r)
            prompt = (
                None
                if not p
                else dict(
                    id=str(p.id),
                    category=p.category,
                    question=p.prompt,
                    binding=p.binding,
                    key=p.key,
                )
            )
            return dict(
                id=str(r.id),
                status=r.status,
                objective=r.objective,
                provider_profile=r.model,
                spend=r.spend,
                limits=r.limits,
                progress=await run_progress(u, r, p is not None),
                issue_total=await total(u),
                plan=r.plan,
                classification=r.disposition,
                pending=prompt,
                conclusion=r.conclusion,
                available=["respond", "cancel"]
                if p
                else ["resume", "cancel"]
                if r.status in ACTIVE
                else [],
            )

    async def latest(self) -> Payload:
        async with self.store.transaction("latest") as u:
            rid = await u.db.scalar(
                select(Run.id)
                .where(
                    Run.organization_id == u.org, Run.issue_id == u.issue, Run.actor_id == u.actor
                )
                .order_by(Run.created_at.desc())
                .limit(1)
            )
            if not rid:
                raise Failure(404, "not_found")
        return await self.inspect(rid)

    async def events(self, rid: UUID, after: int = 0) -> list[Payload]:
        async with self.store.transaction("timeline") as u:
            await get_run(u, rid)
            rows = await u.db.scalars(
                select(Progress)
                .where(
                    Progress.organization_id == u.org,
                    Progress.issue_id == u.issue,
                    Progress.run_id == rid,
                    Progress.sequence > after,
                )
                .order_by(Progress.sequence)
                .limit(50)
            )
            return [
                dict(sequence=x.sequence, kind=x.kind, at=x.created_at.isoformat(), detail=x.detail)
                for x in rows
            ]

    async def cancel(self, rid: UUID) -> None:
        async with self.store.transaction("cancel", write=True) as u:
            await cancel_run(u, rid)

    async def respond(self, rid: UUID, iid: UUID, data: Answer) -> str | None:
        async with self.store.transaction("human_reply", write=True) as u:
            from resolveos.flow.core import STOP

            if (await fetch(u.db, u.access, u.issue)).status in STOP:
                raise Failure(409, "inactive_issue")
            from resolveos.engineering.review import confirm

            r = await u.db.scalar(
                select(Run).where(
                    Run.organization_id == u.org, Run.issue_id == u.issue, Run.id == rid
                )
            )
            if not r:
                raise Failure(404, "not_found")
            p = await pending(u, r)
            if (
                p
                and p.category == "CLARIFICATION"
                and p.id == iid
                and r.actor_id != u.actor
                and (await fetch(u.db, u.access, u.issue)).reported_by == u.actor
                and await disclosed(u, p)
            ):
                if data.binding != p.binding:
                    raise Failure(409, "review_mismatch")
            elif "product" in r.capabilities:
                from resolveos.product.governance import respond
                from resolveos.product.repository import get

                item = await get(u, Interrupt, iid)
                if item.category == "PRD":
                    await respond(u, r, item, data)
                    from resolveos.flow.tracking import changed

                    await changed(u, r, item)
                    return "RECORDED"
                if item.category == "CLARIFICATION" and item.id == iid and item.run_id == r.id:
                    if (
                        u.access.role == Role.REQUESTER
                        and (await fetch(u.db, u.access, u.issue)).reported_by != u.actor
                    ):
                        raise Failure(403, "forbidden")
                else:
                    r = await get_run(u, rid)
            elif not p or p.category != "PATCH":
                r = await get_run(u, rid)
            else:
                u.require(Role.ENGINEER, Role.ADMIN)
            if not p or p.id != iid or not r.waiting_since:
                raise Failure(409, "not_pending")
            issue = await fetch(u.db, u.access, u.issue)
            if not data.response.strip():
                raise Failure(422, "empty_answer")
            if p.category != "CLARIFICATION":
                u.access.require(Permission.ISSUE_AUDIT_READ)
                choices = {"APPROVE", "DENY"}
                if p.category == "PATCH":
                    choices.update({"CHANGES", "TESTS", "REINVESTIGATE"})
                if data.choice not in choices or data.binding != p.binding:
                    raise Failure(409, "review_mismatch")
                stale = p.version != issue.version or p.memory_version != await u.version()
                if p.category == "PATCH":
                    stale = not await confirm(u, r, p, "STALE" if stale else data.choice) or stale
                if stale:
                    p.status = "STALE"
                    await end(u, r, "ESCALATED", "stale_review")
                    return None
            elif data.choice not in ("PARTIAL", "ANSWER"):
                raise Failure(422, "expected_answer")
            answer = safe(data.response.strip())
            if p.question_id:
                msg = await reply(u.db, u.access, u.issue, answer, iid)
                p.reply_id = msg.id
                q = await u.get(Record, p.question_id)
                if q.kind != Kind.QUESTION or q.answer_id:
                    raise Failure(409, "question_changed")
                ev = await from_message(u, msg)
                q.answer_id = ev.id
                await u.log(
                    "partial_answer" if data.choice == "PARTIAL" else "answer", q, evidence_id=ev.id
                )
            p.responded_at = now()
            p.status = (
                "DENY" if data.choice in ("CHANGES", "TESTS", "REINVESTIGATE") else data.choice
            )
            r.deadline += p.responded_at - r.waiting_since
            r.waiting_since = None
            r.status = "RUNNING"
            r.spend = r.spend | dict(stalled=0)
            await event(
                u,
                r,
                "HUMAN_RESPONSE",
                interrupt=str(iid),
                message=str(p.reply_id) if p.reply_id else None,
                review=answer if not p.question_id else None,
                choice=data.choice,
                reviewer=str(u.actor) if p.category == "PATCH" else None,
            )
            if p.category == "PATCH":
                # Retain an audit-only decision reference without copying feedback or changing
                # the memory version bound to the approval.
                await capture(
                    u,
                    Source.EVENT,
                    str(iid),
                    f"Patch review {data.choice} for {rid}",
                    "human_patch_review",
                    outcome=data.choice,
                )
                await end(
                    u,
                    r,
                    "HANDOFF_REQUIRED",
                    "patch_review",
                    choice=data.choice,
                    verified_resolution=False,
                )
            from resolveos.flow.tracking import changed

            if await changed(u, r, p):
                return "RECORDED"
            return "RECORDED" if "product" in r.capabilities and r.actor_id != u.actor else None


async def cancel_run(u: Unit, rid: UUID) -> None:
    r = await get_run(u, rid, admin_cancel=True)
    if r.status not in ACTIVE:
        raise Failure(409, "inactive")
    p = await pending(u, r)
    if p:
        p.status = "CANCELLED"
        if p.category == "PATCH":
            from resolveos.engineering.review import confirm

            await confirm(u, r, p, "CANCELLED")
    for a in await actions(u, r):
        if not a.finished:
            a.status = "UNKNOWN_OUTCOME" if a.status in ("RESERVED", "RUNNING") else "CANCELLED"
            a.finished = now()
    await end(u, r, "CANCELLED", "operator_cancelled")
