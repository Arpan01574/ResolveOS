"""Owner-initiated, campaign-bound graph work. No browser-selected tools or privileges."""

import asyncio
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import Field

from resolveos.core.errors import Failure
from resolveos.engineering.contracts import Objective
from resolveos.flow.contracts import Settings
from resolveos.flow.core import STAFF, STOP, case, notify, record, required, wake
from resolveos.flow.models import Change
from resolveos.flow.queue import enqueue
from resolveos.memory.contracts import Data, digest
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.product.repository import scoped

from .contracts import ACTIVE
from .gateway import Config
from .models import Interrupt, Payload, Run
from .quota import Blocked, Ledger
from .routing import PROFILE

if TYPE_CHECKING:
    from .runtime import Runtime


class Confirmation(Data):
    binding: str = Field(pattern="^[0-9a-f]{64}$")


@dataclass(frozen=True)
class Plan:
    stage: str
    prior: UUID | None
    version: int
    cycle: int
    profile: str | None
    retry_of: UUID | None = None

    def binding(self, u: Unit, config: Config) -> str:
        return digest(f"{u.org}/{u.issue}/{u.actor}/{self}/{config.options.model_dump_json()}")


async def stamp(u: Unit, rid: UUID) -> Change | None:
    result: Change | None = await u.db.scalar(
        scoped(u, Change).where(
            Change.kind == "DISPATCH", Change.detail["run"].as_string() == str(rid)
        )
    )
    return result


async def plan(u: Unit, cfg: Settings) -> Plan:
    u.require(*STAFF)
    c = await required(u)
    if c.owner != u.actor:
        raise Failure(403, "owner_required")
    issue = await fetch(u.db, u.access, u.issue)
    if issue.status in STOP | {"DELIVERED", "VALIDATING", "PROPOSED_RESOLUTION", "IN_PROGRESS"}:
        raise Failure(409, "inactive_issue")
    last = await u.db.scalar(scoped(u, Run).order_by(Run.created_at.desc()).limit(1))
    if last and last.status in ACTIVE:
        raise Failure(409, "active_run")
    stage = "investigation"
    if last:
        start = await stamp(u, last.id)
        if start and start.cycle == c.cycle:
            if last.actor_id != u.actor or last.model != PROFILE:
                raise Failure(403, "owner_required")
            # A completed handoff is a proposal. Only current, committed evidence
            # and an explicit new owner confirmation allow a specialist segment.
            terminal = await u.db.scalar(
                scoped(u, Change)
                .where(
                    Change.kind == "RUN_CHANGED", Change.detail["run"].as_string() == str(last.id)
                )
                .order_by(Change.sequence.desc())
                .limit(1)
            )
            label = str(last.disposition.get("label"))
            target = {"BUG": "engineering", "NEW_FEATURE": "product", "ENHANCEMENT": "product"}.get(
                label
            )
            if (
                last.status == "HANDOFF_REQUIRED"
                and start.detail["stage"] in {"investigation", "recovery"}
                and target
                and target == last.conclusion.get("destination")
                and last.disposition.get("committed")
                and last.disposition.get("evidence")
                and label == issue.classification
                and terminal
                and terminal.version == issue.version
            ):
                stage = target
            elif cfg.recheck_run == last.id:
                # One operator-bound retry of a read-only check, with a new owner confirmation.
                if not (
                    cfg.recovery_run
                    and cfg.campaign
                    and start.detail.get("prior") == str(cfg.recovery_run)
                    and start.detail.get("campaign") == cfg.campaign
                    and start.detail.get("stage") == "recovery"
                    and not start.detail.get("retry_of")
                    and start.detail.get("confirmed_version") == issue.version
                    and last.status == "ESCALATED"
                    and last.conclusion.get("reason") == "changed_evidence"
                    and last.spend.get("calls") == 0
                    and not last.disposition
                    and terminal
                    and terminal.version == issue.version
                ):
                    raise Failure(409, "review_outcome")
                return Plan("recovery", cfg.recovery_run, issue.version, c.cycle, None, last.id)
            elif cfg.recovery_run == last.id:
                if not (
                    cfg.campaign
                    and start.detail.get("campaign")
                    and start.detail["campaign"] == cfg.campaign
                    and start.detail["stage"] == "investigation"
                    and last.status == "ESCALATED"
                    and last.conclusion.get("reason") == "json_validate_failed"
                    and not last.disposition.get("committed")
                    and terminal
                    and terminal.version == issue.version
                ):
                    raise Failure(409, "review_outcome")
                stage = "recovery"
            elif not terminal or terminal.version == issue.version:
                raise Failure(409, "review_outcome")
        elif not start and issue.status != "REOPENED":
            raise Failure(409, "review_outcome")
    profile = cfg.repair_profile if stage == "engineering" else None
    if stage == "engineering" and not profile:
        raise Failure(403, "repository_not_delegated")
    return Plan(stage, last.id if last else None, issue.version, c.cycle, profile)


def permitted(config: Config, cfg: Settings, org: UUID, issue: UUID) -> None:
    config.require_groq(org)
    if not cfg.resume or "RESUME" not in cfg.enabled or cfg.investigation_issue != issue:
        raise Failure(403, "dispatch_disabled")
    if not cfg.campaign or cfg.campaign != config.options.campaign:
        raise Failure(403, "campaign_required")
    if config.crm_organization != org:
        raise Failure(403, "crm_scope_required")
    if cfg.timeout <= config.options.seconds:
        raise Failure(409, "worker_timeout")
    ledger = config.options.ledger
    if (
        not ledger.is_absolute()
        or ledger.resolve() != (Path.cwd() / ".resolve_cache/groq.sqlite3").resolve()
        or not ledger.is_file()
    ):
        raise Failure(503, "accounting_unavailable")


def capacity(config: Config, repair: bool, recovery: bool = False) -> None:
    ledger = Ledger(config.options)
    try:
        if repair:
            ledger.preflight(readonly=True)
            if config.options.protect_repair and config.organization and config.options.campaign:
                with ledger.snapshot() as db:
                    if (
                        ledger.review_status(db, config.organization, config.options.campaign)
                        != "passed"
                    ):
                        raise Blocked("review_check_required")
        else:
            with ledger.snapshot() as db:
                ledger.inspect_campaign(db)
                if recovery:
                    if not config.organization:
                        raise Failure(403, "owner_required")
                    ledger.require_review_check(db, config.organization)
    except Blocked as exc:
        raise Failure(429, exc.code) from None
    except (sqlite3.Error, OSError):
        raise Failure(503, "accounting_unavailable") from None


async def prepare(agent: "Runtime", cfg: Settings) -> tuple[Plan, str]:
    async with agent.store.transaction("dispatch_preview") as u:
        u.require(*STAFF)
        permitted(agent.config, cfg, u.org, u.issue)
        selection = await plan(u, cfg)
        if selection.stage == "recovery" and not agent.config.options.recovery_stop:
            raise Failure(409, "repair_budget")
        if selection.stage in {"engineering", "recovery"}:
            from resolveos.engineering.registry import approved

            approved(u)
        key = selection.binding(u, agent.config)
    await asyncio.to_thread(
        capacity, agent.config, selection.stage == "engineering", selection.stage == "recovery"
    )
    return selection, key


async def submit(agent: "Runtime", data: Confirmation) -> Payload:
    cfg = Settings()
    selection, key = await prepare(agent, cfg)
    if key != data.binding:
        raise Failure(409, "stale_dispatch")
    objective = None
    if selection.stage == "engineering":
        async with agent.store.transaction("dispatch_scope") as u:
            from resolveos.persistence.models import Message

            first = await u.db.scalar(u.scoped(Message).where(Message.sequence_number == 1))
            if not first or not cfg.repair_profile or len(first.content.strip()) < 8:
                raise Failure(409, "missing_objective")
            objective = Objective(
                profile=cfg.repair_profile,
                scope="Authorized synthetic CollectCRM organization",
                observed=first.content[:340],
                expected="Follow the current approved business documentation.",
            )
    rid = await agent.start(
        product=selection.stage == "product", engineering=objective, dispatch=selection
    )
    return dict(id=str(rid), status="QUEUED", stage=selection.stage)


async def schedule(u: Unit, r: Run, selection: Plan, campaign: str) -> None:
    c = await required(u)
    await record(
        u,
        c,
        "DISPATCH",
        "Owner confirmed recovery"
        if selection.stage == "recovery"
        else "Owner confirmed investigation",
        status="INVESTIGATING",
        run=str(r.id),
        stage=selection.stage,
        confirmed_version=selection.version,
        retry_of=str(selection.retry_of) if selection.retry_of else None,
        prior=str(selection.prior) if selection.prior else None,
        profile=selection.profile,
        campaign=campaign,
    )
    await enqueue(u, c, "RESUME", str(r.id), run=r.id, actor=u.actor, campaign=campaign)
    await wake(u, c)


async def disclosed(u: Unit, p: Interrupt) -> bool:
    return bool(
        await u.db.scalar(
            scoped(u, Change).where(
                Change.kind == "QUESTION_SHARED",
                Change.detail["interrupt"].as_string() == str(p.id),
                Change.detail["binding"].as_string() == p.binding,
            )
        )
    )


async def share(agent: "Runtime", rid: UUID, iid: UUID, data: Confirmation) -> Payload:
    from .service import get_run, pending

    async with agent.store.transaction("share_question", write=True) as u:
        u.require(*STAFF)
        c = await required(u)
        r = await get_run(u, rid)
        p = await pending(u, r)
        issue = await fetch(u.db, u.access, u.issue)
        if c.owner != u.actor or issue.status in STOP:
            raise Failure(403, "owner_required")
        if (
            not p
            or p.id != iid
            or p.category != "CLARIFICATION"
            or p.binding != data.binding
            or p.version != issue.version
        ):
            raise Failure(409, "not_pending")
        if not await disclosed(u, p):
            await record(
                u,
                c,
                "QUESTION_SHARED",
                "Owner shared a clarification with reporter",
                run=str(rid),
                interrupt=str(iid),
                binding=p.binding,
            )
            await notify(
                u,
                issue.reported_by,
                "question/" + str(iid),
                "MISSING_INFORMATION",
                "A question is ready in the issue conversation.",
            )
            await wake(u, c)
        return {"status": "SHARED"}


async def view(agent: "Runtime") -> Payload:
    async with agent.store.transaction("dispatch_view") as u:
        issue = await fetch(u.db, u.access, u.issue)
        c = await case(u)
        response: Payload = {
            "reason": "provider_disabled"
            if agent.config.provider == "disabled"
            else "owner_required"
        }
        p = await u.db.scalar(
            scoped(u, Interrupt).where(
                Interrupt.category == "CLARIFICATION", Interrupt.status == "PENDING"
            )
        )
        if p and c and issue.status not in STOP:
            shared = await disclosed(u, p)
            if u.actor == issue.reported_by and shared:
                response["question"] = dict(
                    id=str(p.id),
                    run=str(p.run_id),
                    category=p.category,
                    question=p.prompt,
                    binding=p.binding,
                )
            if (
                u.actor == c.owner == p.actor_id
                and u.access.role in STAFF
                and u.actor != issue.reported_by
            ):
                response["shared"] = shared
        if u.access.role not in STAFF or agent.config.provider == "disabled":
            return response
    try:
        selection, key = await prepare(agent, Settings())
    except Failure as exc:
        response["reason"] = exc.code
    else:
        response.update(reason=None, stage=selection.stage, binding=key)
    return response
