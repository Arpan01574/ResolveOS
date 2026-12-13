"""Short transactions around a bounded graph segment or read-only observation."""

import asyncio
import logging
import random
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from resolveos.agent.gateway import Config, Provider
from resolveos.agent.intake import permitted, stamp
from resolveos.agent.models import Interrupt, Payload, Run
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.readiness import authenticate
from resolveos.agent.routing import PROFILE
from resolveos.agent.runtime import Runtime
from resolveos.core.errors import Failure
from resolveos.core.logging import record
from resolveos.engineering.github import RetryLater
from resolveos.memory.store import Store, Unit
from resolveos.ops.generation import generation
from resolveos.persistence.issues import fetch
from resolveos.product.governance import approved
from resolveos.product.repository import get, latest, scoped

from . import remote
from .contracts import Settings
from .core import STAFF, STOP, block, notice_text, notify, remind, required, wake
from .models import Block, Case, Job
from .queue import Lease, Sessions, audit, claim, clear, clock, enqueue, fence, renew
from .tracking import reconcile

log = logging.getLogger("resolveos.flow")


async def current(u: Unit, j: Job) -> Case:
    u.require(*STAFF)
    c = await required(u)
    if j.cycle != c.cycle or (await fetch(u.db, u.access, u.issue)).status in STOP:
        raise Failure(409, "inactive_issue")
    if j.kind == "RESUME" and c.owner != u.actor:
        raise Failure(403, "ownership_changed")
    return c


@dataclass(frozen=True)
class Guarded(Store):
    lease: Lease

    @asynccontextmanager
    async def transaction(self, operation: str, *, write: bool = False) -> AsyncIterator[Unit]:
        async with super().transaction(operation, write=write) as u:
            j = await fence(u.db, self.lease, lock=False)
            await current(u, j)
            u.metrics["flow_job"] = str(j.id)
            yield u
            if write:
                await fence(u.db, self.lease)


async def ready(u: Unit, j: Job) -> Run | None:
    assert j.run_id
    r = await get(u, Run, j.run_id)
    if r.actor_id != u.actor or ("repair" in r.capabilities and not await stamp(u, r.id)):
        raise Failure(403, "background_denied")
    if r.status not in {"CREATED", "RUNNING"}:
        return None
    last = await u.db.scalar(
        scoped(u, Interrupt)
        .where(Interrupt.run_id == r.id)
        .order_by(Interrupt.created_at.desc())
        .limit(1)
    )
    if (last.id if last else None) != j.interrupt_id:
        return None
    if last and last.status == "APPROVE" and last.category == "PRD":
        row = await latest(u)
        if not row:
            raise Failure(409, "approval_required")
        from resolveos.product.models import Review

        decision = await approved(u, row)
        review = await get(u, Review, decision.review_id)
        if review.interrupt_id != last.id or await u.db.scalar(
            scoped(u, Block)
            .where(Block.resolved.is_(None), Block.category.in_(("MANUAL", "RECONCILE")))
            .limit(1)
        ):
            raise Failure(409, "obsolete_approval")
    return r


class Worker:
    def __init__(
        self,
        sessions: Sessions,
        org: UUID,
        url: str,
        cfg: Settings,
        *,
        provider: Provider | None = None,
    ):
        self.sessions = sessions
        self.org = org
        self.url = url
        self.cfg = cfg
        self.provider = provider
        self.active = 0
        self.failures = 0

    async def external(self, store: Guarded, lease: Lease) -> Payload | None:
        if lease.kind == "POLL":
            if not self.cfg.remote:
                raise Failure(403, "remote_disabled")
            async with store.transaction("prepare_poll") as u:
                job = await get(u, Job, lease.id)
                assert job.run_id
                client, prior = await remote.authorize(u, job.run_id)
            return remote.summary(await client.status(prior))
        if lease.kind != "RESUME":
            return None
        async with store.transaction("prepare_resume") as u:
            job = await get(u, Job, lease.id)
            r = await ready(u, job)
            if not r:
                return None
            rid = r.id
            dispatch = await stamp(u, rid)
            if dispatch and (
                dispatch.cycle != job.cycle
                or dispatch.detail.get("campaign") != job.campaign
                or (
                    "repair" in r.capabilities
                    and dispatch.detail.get("profile") != self.cfg.repair_profile
                )
            ):
                raise Failure(403, "dispatch_changed")
            if self.provider and r.model == "fixture":
                config = Config(
                    _env_file=None, provider="disabled", model="fixture", crm_organization=lease.org
                )
            else:
                if self.provider or not self.cfg.resume or r.model != PROFILE or not job.campaign:
                    raise Blocked("campaign_required")
                config = Config()
                if dispatch:
                    permitted(config, self.cfg, u.org, u.issue)
                if dispatch and dispatch.detail.get("generation") != generation(config, self.cfg):
                    from resolveos.product.repository import scoped

                    from .models import Change

                    renewal = await u.db.scalar(
                        scoped(u, Change)
                        .where(
                            Change.kind == "RESUME_CONFIRMED",
                            Change.cycle == job.cycle,
                            Change.detail["run"].as_string() == str(rid),
                        )
                        .order_by(Change.sequence.desc())
                        .limit(1)
                    )
                    if (
                        not renewal
                        or renewal.actor_id != r.actor_id
                        or self.cfg.continuation_run != rid
                        or config.options.guard_backend != "local"
                        or (
                            renewal.detail.get("interrupt") != str(job.interrupt_id)
                            if renewal.detail.get("checkpoint") == "clarification"
                            else renewal.detail.get("interrupt")
                            != r.conclusion.get("capacity_wait", {}).get("action")
                        )
                        or renewal.detail.get("campaign") != job.campaign
                        or renewal.detail.get("generation") != generation(config, self.cfg)
                    ):
                        raise Failure(409, "worker_generation_mismatch")
                if (
                    config.provider != "groq_free"
                    or job.campaign != config.options.campaign
                    or job.campaign != self.cfg.campaign
                ):
                    raise Blocked("campaign_changed")
        if not self.provider:
            await asyncio.to_thread(Ledger(config.options).resume_check, rid)
            config.require_groq(lease.org)
            # Bind the probe and the eventual decision to the same config snapshot.
            # A rejected or indeterminate credential must leave the action unsent.
            try:
                await asyncio.to_thread(authenticate, config, tracked_only=True)
            except Failure as exc:
                raise Failure(409, exc.code) from None
        await Runtime(store, self.url, config, provider=self.provider).resume(rid)
        return None

    async def apply(self, u: Unit, c: Case, j: Job, result: Payload | None) -> None:
        if j.kind == "POLL":
            assert j.run_id and result
            _, prior = await remote.authorize(u, j.run_id)
            if prior["commit"] != result["commit"] or prior["number"] != result["number"]:
                raise Failure(409, "pull_mismatch")
            await remote.observe(u, c, j.run_id, result)
            if result["state"] == "open":
                await enqueue(
                    u,
                    c,
                    "POLL",
                    str(j.id),
                    delay=self.cfg.tracking,
                    run=j.run_id,
                    actor=u.actor,
                    cfg=self.cfg,
                )
            return
        await reconcile(u, c, self.cfg)
        if j.kind == "TRACK":
            await wake(u, c, delay=self.cfg.tracking, cfg=self.cfg)
        if j.kind == "REMIND":
            assert j.blocker_id
            b = await get(u, Block, j.blocker_id)
            if b.resolved or j.ordinal > self.cfg.maximum:
                return
            key = f"reminder/{b.id}/{j.ordinal}"
            notice = await notify(u, b.responsible, key, "FOLLOW_UP", notice_text(b.category))
            if notice:
                from .core import record

                await record(
                    u,
                    c,
                    "REMINDER_SENT",
                    b.category,
                    blocker=str(b.id),
                    ordinal=j.ordinal,
                    recipient=str(b.responsible),
                    notice=str(notice),
                )
                await remind(u, c, b, j.ordinal + 1, self.cfg)

    async def perform(self, lease: Lease, start: float) -> None:
        store = Guarded(self.sessions, lease.org, lease.actor, lease.issue, lease)
        result = await self.external(store, lease)
        async with Store(self.sessions, lease.org, lease.actor, lease.issue).transaction(
            "worker_commit", write=True
        ) as u:
            j = await fence(u.db, lease)
            c = await current(u, j)
            u.metrics["flow_job"] = str(lease.id)
            await self.apply(u, c, j, result)
            j = await fence(u.db, lease)
            u.db.add(audit(j, "SUCCEEDED", await clock(u.db), duration=elapsed(start)))
            clear(j, "SUCCEEDED")

    async def failed(self, lease: Lease, start: float, exc: Exception) -> None:
        code = exc.code if isinstance(exc, (Failure, Blocked)) else "worker_unavailable"
        if isinstance(exc, TimeoutError):
            code = "execution_timeout"
        delay = exc.delay if isinstance(exc, RetryLater) else 0
        retry = (
            not isinstance(exc, (Blocked, Failure))
            or isinstance(exc, Failure)
            and (exc.status in {429, 502, 503} or code == "worker_busy")
        )
        if code in {
            "provider_unavailable",
            "github_status_401",
            "github_status_403",
            "github_status_404",
        }:
            retry = False
        if lease.kind == "RESUME" and retry and code != "worker_busy":
            code = "unknown_outcome"
            retry = False
        async with self.sessions.begin() as db:
            j = await fence(db, lease)
            now = await clock(db)
            due = None
            if (
                code == "capacity_wait"
                and j.kind == "RESUME"
                and self.cfg.resume
                and j.campaign
                and j.campaign == self.cfg.campaign
                and j.run_id
                and j.generation < j.max_attempts
            ):
                run = await db.get(Run, j.run_id)
                if (
                    run
                    and run.organization_id == j.organization_id
                    and run.issue_id == j.issue_id
                    and run.status == "RUNNING"
                    and run.model == PROFILE
                ):
                    marker = run.conclusion.get("capacity_wait", {})
                    if (
                        marker.get("campaign") == j.campaign
                        and marker.get("eligible")
                        and 0 < marker.get("defer_seconds", 0) <= 86401
                        and marker.get("reason")
                        in {"daily_exhausted", "minute_exhausted", "provider_limit", "circuit_open"}
                    ):
                        due = datetime.fromisoformat(marker["eligible"]) + timedelta(seconds=1)
            if due:
                state = "RETRY"
            elif retry and delay <= self.cfg.ceiling and j.generation < j.max_attempts:
                state = "RETRY"
            elif retry and delay <= self.cfg.ceiling:
                state = "DEAD_LETTER"
            else:
                state = "PAUSED"
            db.add(audit(j, state, now, error=code, duration=elapsed(start)))
            if state == "RETRY":
                window = min(self.cfg.ceiling, self.cfg.backoff * 2 ** (j.generation - 1))
                j.due = (
                    max(due, now)
                    if due
                    else now + timedelta(seconds=max(delay, random.uniform(window / 2, window)))
                )
            clear(j, state, code)
        if state != "RETRY":
            await self.alert(
                lease,
                state,
                "CAMPAIGN_REQUIRED"
                if isinstance(exc, Blocked) or code == "provider_unavailable"
                else "JOB_FAILED",
            )

    async def alert(self, lease: Lease, state: str, category: str) -> None:
        from sqlalchemy import select

        from resolveos.domain.enums import Role
        from resolveos.persistence.models import Membership, User

        async with self.sessions() as db:
            admin = await db.scalar(
                select(Membership.user_id)
                .join(User, Membership.user_id == User.id)
                .where(
                    Membership.organization_id == lease.org,
                    Membership.is_active,
                    Membership.role == Role.ADMIN,
                    User.is_active,
                )
                .order_by(Membership.user_id)
                .limit(1)
            )
        if admin:
            async with Store(self.sessions, lease.org, admin, lease.issue).transaction(
                "worker_alert", write=True
            ) as u:
                c = await required(u)
                j = await get(u, Job, lease.id)
                if (
                    j.state == state
                    and c.cycle == j.cycle
                    and (await fetch(u.db, u.access, u.issue)).status not in STOP
                ):
                    u.metrics["flow_job"] = str(lease.id)
                    prefix = "dead/" if state == "DEAD_LETTER" else "paused/"
                    await block(
                        u, c, category, prefix + str(lease.id), notice_text(category), admin
                    )
                    if lease.kind == "TRACK":
                        await wake(u, c, delay=self.cfg.tracking, cfg=self.cfg)

    async def beat(self, lease: Lease) -> None:
        while True:
            await asyncio.sleep(self.cfg.heartbeat)
            await renew(self.sessions, lease, self.cfg)

    async def execute(self, lease: Lease) -> None:
        if self.org != lease.org:
            raise Failure(403, "worker_scope")
        if lease.exhausted:
            await self.alert(lease, "DEAD_LETTER", "JOB_FAILED")
            return
        start = time.monotonic()
        outcome = "finished"
        self.active += 1
        heart = asyncio.create_task(self.beat(lease))
        task = asyncio.create_task(self.perform(lease, start))
        try:
            async with asyncio.timeout(self.cfg.timeout):
                done, _ = await asyncio.wait([task, heart], return_when=asyncio.FIRST_COMPLETED)
                for item in done:
                    item.result()
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except Exception as exc:
            outcome = type(exc).__name__
            self.failures += 1
            task.cancel()
            heart.cancel()
            await asyncio.gather(task, heart, return_exceptions=True)
            if not isinstance(exc, Failure) or exc.code != "lost_lease":
                try:
                    await self.failed(lease, start, exc)
                except (Failure, SQLAlchemyError, OSError):
                    outcome = "deferred_recovery"
        finally:
            task.cancel()
            heart.cancel()
            await asyncio.gather(task, heart, return_exceptions=True)
            self.active -= 1
            record(
                log,
                200 if outcome == "finished" else 503,
                operation=lease.kind,
                org=str(lease.org),
                issue=str(lease.issue),
                job=str(lease.id),
                generation=lease.generation,
                duration_ms=elapsed(start),
                outcome=outcome,
            )

    async def once(self) -> bool:
        lease = await claim(self.sessions, self.org, self.cfg)
        if not lease:
            return False
        await self.execute(lease)
        return True


def elapsed(start: float) -> int:
    return int((time.monotonic() - start) * 1000)
