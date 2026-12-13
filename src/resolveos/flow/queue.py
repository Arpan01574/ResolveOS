"""PostgreSQL leases. Enqueue with the domain transaction, claim and renew separately."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resolveos.core.admission import admit
from resolveos.core.errors import Failure
from resolveos.memory.store import Unit
from resolveos.product.repository import scoped

from .contracts import JobKind, Settings
from .models import Attempt, Case, Job

type Sessions = async_sessionmaker[AsyncSession]
ACTIVE = ("PENDING", "RETRY", "RUNNING")


@dataclass(frozen=True)
class Lease:
    org: UUID
    issue: UUID
    actor: UUID
    id: UUID
    generation: int
    worker: str
    kind: str
    exhausted: bool = False


async def clock(db: AsyncSession) -> datetime:
    stamp: datetime = (await db.execute(select(func.clock_timestamp()))).scalar_one()
    return stamp


async def enqueue(
    u: Unit,
    c: Case,
    kind: JobKind,
    key: str,
    *,
    delay: int = 0,
    run: UUID | None = None,
    interrupt: UUID | None = None,
    blocker: UUID | None = None,
    ordinal: int = 0,
    actor: UUID | None = None,
    cfg: Settings | None = None,
    campaign: str | None = None,
) -> Job:
    settings = cfg or Settings()
    identity = f"{c.cycle}/{kind}/{key}"
    old = await u.db.scalar(scoped(u, Job).where(Job.key == identity))
    if old:
        return old
    # Reserve room for tracking when optional polls or resumes saturate admission.
    await admit(
        u.db,
        u.org,
        "queue",
        select(func.count())
        .select_from(Job)
        .where(Job.organization_id == u.org, Job.state.in_(ACTIVE)),
        settings.backlog + (max(1, settings.backlog // 10) if kind == "TRACK" else 0),
    )
    return await u.insert(
        Job(
            **(u.keys | {"actor_id": actor or c.owner or u.actor}),
            cycle=c.cycle,
            key=identity,
            kind=kind,
            priority={"RESUME": 3, "REMIND": 2, "TRACK": 1, "POLL": 0}[kind],
            max_attempts=settings.attempts,
            due=await clock(u.db) + timedelta(seconds=delay),
            run_id=run,
            interrupt_id=interrupt,
            blocker_id=blocker,
            ordinal=ordinal,
            campaign=campaign,
        )
    )


def audit(
    j: Job, outcome: str, now: datetime, *, error: str | None = None, duration: int = 0
) -> Attempt:
    return Attempt(
        organization_id=j.organization_id,
        issue_id=j.issue_id,
        actor_id=j.actor_id,
        job_id=j.id,
        generation=j.generation,
        worker=j.worker or "operator",
        outcome=outcome,
        error=error,
        delay_ms=min(2147483647, max(0, int((now - j.due).total_seconds() * 1000))),
        duration_ms=min(2147483647, duration),
    )


def clear(j: Job, state: str, error: str | None = None) -> None:
    j.state = state
    j.worker = None
    j.expires = None
    j.error = error


async def claim(sessions: Sessions, org: UUID, cfg: Settings) -> Lease | None:
    async with sessions.begin() as db:
        now = await clock(db)
        j = await db.scalar(
            select(Job)
            .where(
                Job.organization_id == org,
                Job.kind.in_(cfg.enabled),
                # A scoped worker must never claim (and pause) a sibling's run.
                or_(Job.kind != "RESUME", Job.campaign == cfg.campaign)
                if cfg.resume and cfg.campaign
                else true(),
                or_(Job.kind != "RESUME", Job.issue_id == cfg.investigation_issue)
                if cfg.resume and cfg.investigation_issue
                else true(),
                or_(
                    (Job.state.in_(("PENDING", "RETRY"))) & (Job.due <= now),
                    (Job.state == "RUNNING") & (Job.expires <= now),
                ),
            )
            .order_by(Job.priority.desc(), Job.due, Job.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not j:
            return None
        if j.state == "RUNNING":
            db.add(audit(j, "ABANDONED", now, error="lease_expired"))
            if j.generation >= j.max_attempts:
                db.add(audit(j, "DEAD_LETTER", now, error="lease_expired"))
                clear(j, "DEAD_LETTER", "lease_expired")
                return Lease(
                    org, j.issue_id, j.actor_id, j.id, j.generation, cfg.worker, j.kind, True
                )
        j.state = "RUNNING"
        j.generation += 1
        j.worker = cfg.worker
        j.heartbeat = now
        j.expires = now + timedelta(seconds=cfg.lease)
        db.add(audit(j, "CLAIMED", now))
        return Lease(org, j.issue_id, j.actor_id, j.id, j.generation, cfg.worker, j.kind)


async def fence(db: AsyncSession, lease: Lease, *, lock: bool = True) -> Job:
    stmt = (
        select(Job)
        .where(
            Job.organization_id == lease.org,
            Job.issue_id == lease.issue,
            Job.id == lease.id,
            Job.generation == lease.generation,
            Job.actor_id == lease.actor,
            Job.kind == lease.kind,
            Job.worker == lease.worker,
            Job.state == "RUNNING",
            Job.expires > func.clock_timestamp(),
        )
        .execution_options(populate_existing=True)
    )
    j = await db.scalar(stmt.with_for_update() if lock else stmt)
    if not j:
        raise Failure(409, "lost_lease")
    return j


async def renew(sessions: Sessions, lease: Lease, cfg: Settings) -> None:
    async with sessions.begin() as db:
        j = await fence(db, lease)
        j.heartbeat = await clock(db)
        j.expires = j.heartbeat + timedelta(seconds=cfg.lease)


async def cancel(u: Unit, j: Job, reason: str) -> None:
    # Lock again after the issue lock, since claim transactions do not take that lock.
    current = await u.db.scalar(
        scoped(u, Job)
        .where(Job.id == j.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if current and current.state in ACTIVE:
        u.db.add(audit(current, "CANCELLED", await clock(u.db), error=reason))
        clear(current, "CANCELLED", reason)
        await u.db.flush()
