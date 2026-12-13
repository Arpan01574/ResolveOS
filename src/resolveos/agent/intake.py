"""Owner-initiated, campaign-bound graph work. No browser-selected tools or privileges."""

import asyncio
import sqlite3
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from pydantic import Field

from resolveos.core.errors import Failure
from resolveos.engineering.contracts import Objective
from resolveos.flow.contracts import Settings
from resolveos.flow.core import STAFF, STOP, case, notify, record, required, wake
from resolveos.flow.models import Change, Job
from resolveos.flow.queue import clock, enqueue
from resolveos.memory.contracts import Data, digest
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.product.repository import scoped

from .contracts import ACTIVE
from .gateway import Config
from .models import Action, Interrupt, Payload, Progress, Run
from .policy import destination
from .quota import Blocked, Ledger
from .routing import PRIMARY, PROFILE, RepairLink
from .source_evidence import SourceRefs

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
    daily_retry: bool = False
    transport_retry: bool = False
    decision_retry: bool = False
    evidence_gap: str | None = None
    source_refs: SourceRefs = ()
    checkpoint: tuple[UUID, str] | None = field(default=None, repr=False)
    format_only: bool = field(default=False, repr=False)
    intake_receipt: str | None = field(default=None, repr=False)
    reply_receipt: str | None = field(default=None, repr=False)
    report_receipt: str | None = field(default=None, repr=False)
    format_receipt: str | None = field(default=None, repr=False)
    capability_receipt: str | None = field(default=None, repr=False)
    operator_scope: str | None = field(default=None, compare=False, repr=False)

    def binding(self, u: Unit, config: Config) -> str:
        from resolveos.ops.generation import SOURCE

        scope = f"{u.org}/{u.issue}/{u.actor}/{self}/{SOURCE}/{config.options.model_dump_json()}"
        if self.intake_receipt:
            scope += f"/read-proposal/{self.intake_receipt}"
        if self.reply_receipt:
            scope += f"/answered-history/{self.reply_receipt}"
        if self.report_receipt:
            scope += f"/unexecuted-report/{self.report_receipt}"
        if self.format_receipt:
            scope += f"/selection-format/{self.format_receipt}"
        if self.capability_receipt:
            scope += f"/capability-evidence/{self.capability_receipt}"
        return digest(f"{scope}/{self.checkpoint}" if self.checkpoint else scope)


async def stamp(u: Unit, rid: UUID) -> Change | None:
    result: Change | None = await u.db.scalar(
        scoped(u, Change).where(
            Change.kind == "DISPATCH", Change.detail["run"].as_string() == str(rid)
        )
    )
    return result


def declined_format(usage: Payload) -> bool:
    calls = usage.get("invocations", [])
    return bool(
        len(calls) == 1
        and calls[0].get("outcome") == "json_validate_failed"
        and calls[0].get("status") == 400
        and calls[0].get("task") == "classification"
        and calls[0].get("response_format") == "json_schema"
        and usage.get("checks", {}).get("sent") is False
    )


def report_wait(rows: list[Action], wait: Payload) -> bool:
    """Only a local hold on the old reasoning route can be reconsidered early."""
    from .orchestration import empty_report

    if len(rows) != 2:
        return False
    first, pending = rows
    checks = pending.usage.get("checks", {})
    return bool(
        first.usage.get("checks", {}).get("phase") == "answered_clarification"
        and first.usage.get("checks", {}).get("guard") == "passed"
        and empty_report(
            dict(status=first.status, decision=first.decision, observation=first.observation)
        )
        and pending.status == "RESERVED"
        and pending.decision is None
        and pending.usage.get("invocations") == []
        and wait.get("step") == pending.step == 2
        and wait.get("action") == str(pending.id)
        and wait.get("reason") == checks.get("local_refusal") == "daily_exhausted"
        and wait.get("phase") == checks.get("pending_route") == "prior_failure"
        and wait.get("model") == checks.get("pending_model") == PRIMARY
        and wait.get("role") == checks.get("pending_task") == "reasoning"
        and checks.get("sent") is False
        and checks.get("attempted") == 0
        and checks.get("provider_dispatched") is False
        and checks.get("independent_review_invoked") is False
        and checks.get("guard") == "passed"
        and checks.get("guard_backend") == "local"
    )


async def deferred_report(u: Unit, rid: UUID, cfg: Settings, cycle: int) -> Job:
    job = (
        await u.db.scalars(
            scoped(u, Job)
            .where(
                Job.kind == "RESUME",
                Job.run_id == rid,
                Job.cycle == cycle,
                Job.actor_id == u.actor,
                Job.campaign == cfg.campaign,
                Job.state == "RETRY",
                Job.worker.is_(None),
                Job.error == "capacity_wait",
                Job.generation < Job.max_attempts,
            )
            .with_for_update()
        )
    ).one_or_none()
    if not job:
        raise Failure(409, "stale_capacity_checkpoint")
    return job


async def plan(u: Unit, cfg: Settings, repair: RepairLink | None = None) -> Plan:
    u.require(*STAFF)
    c = await required(u)
    if c.owner != u.actor:
        raise Failure(403, "owner_required")
    issue = await fetch(u.db, u.access, u.issue)
    if issue.status in STOP | {"DELIVERED", "VALIDATING", "PROPOSED_RESOLUTION", "IN_PROGRESS"}:
        raise Failure(409, "inactive_issue")
    last = await u.db.scalar(scoped(u, Run).order_by(Run.created_at.desc()).limit(1))
    if repair and (
        not last
        or last.id != repair.predecessor
        or cfg.campaign != f"linked_repair_{repair.interrupted.hex}"
        or cfg.recovery_run
        or cfg.transport_retry_run
        or cfg.recheck_run
        or cfg.daily_retry_run
    ):
        raise Failure(409, "review_outcome")
    if cfg.continuation_run:
        from .service import actions, capacity_window_open, pending

        if (
            repair
            or cfg.recovery_run
            or cfg.daily_retry_run
            or cfg.transport_retry_run
            or cfg.recheck_run
            or not last
            or last.id != cfg.continuation_run
            or last.actor_id != u.actor
            or last.model != PROFILE
            or last.disposition.get("committed")
        ):
            raise Failure(409, "stale_continuation")
        start = await stamp(u, last.id)
        if (
            not start
            or start.cycle != c.cycle
            or start.detail.get("stage") not in {"investigation", "reassessment"}
            or start.detail.get("campaign") != cfg.campaign
        ):
            raise Failure(409, "stale_continuation")
        if cfg.unsent_action:
            from .unsent import checkpoint

            proof = await checkpoint(u, last, cfg, Config())
            return Plan(
                "investigation" if start.detail["stage"] == "investigation" else "reassessment",
                last.id,
                issue.version,
                c.cycle,
                None,
                retry_of=last.id,
                checkpoint=(cfg.unsent_action, proof.binding),
                format_only=start.detail["stage"] == "investigation" and bool(proof.history),
            )
        if last.status == "ESCALATED" and last.conclusion.get("reason") == "tool_use_failed":
            from .recovery import read_receipt

            receipt, _ = await read_receipt(u, last, cfg, Config())
            return Plan(
                "investigation",
                last.id,
                issue.version,
                c.cycle,
                None,
                retry_of=last.id,
                intake_receipt=receipt,
            )
        if last.status == "RUNNING" and (wait := last.conclusion.get("capacity_wait")):
            rows = await actions(u, last)
            if (
                not rows
                or rows[-1].status != "RESERVED"
                or str(rows[-1].id) != wait.get("action")
                or rows[-1].source_version != issue.version
                or rows[-1].memory_version != await u.version()
                or wait.get("campaign") != cfg.campaign
                or not capacity_window_open(last, wait)
            ):
                raise Failure(409, "stale_capacity_checkpoint")
            resume = Plan("capacity", last.id, issue.version, c.cycle, None, retry_of=rows[-1].id)
            if start.detail.get("reply_receipt") and report_wait(rows, wait):
                job = await deferred_report(u, last.id, cfg, c.cycle)
                report_digest = digest(
                    f"{job.id}/{job.generation}/{job.due.isoformat()}/{rows[0].id}/"
                    f"{wait['context']}/{wait['visibility']}/{start.detail['reply_receipt']}"
                )
                return replace(resume, checkpoint=(rows[-1].id, report_digest))
            return resume
        if last.status == "WAITING_FOR_INPUT":
            question = await pending(u, last)
            if (
                not question
                or question.category != "CLARIFICATION"
                or question.status != "PENDING"
                or question.version != issue.version
            ):
                raise Failure(409, "stale_continuation")
            binding = None
            if start.detail.get("unsent_action") and start.detail["stage"] == "reassessment":
                from .unsent import reply_evidence

                if question.memory_version != await u.version():
                    raise Failure(409, "stale_continuation")
                linked = await reply_evidence(u, last, start, question, cfg, Config())
                binding = (question.id, linked.binding)
            return Plan(
                "clarification",
                last.id,
                issue.version,
                c.cycle,
                None,
                retry_of=question.id,
                checkpoint=binding,
            )
        rows = await actions(u, last)
        if start.detail.get("unsent_action") and last.conclusion.get("reason") == "ESCALATE":
            from .unsent import capability_evidence

            evidence = await capability_evidence(u, last, start, cfg, Config())
            return Plan(
                "reassessment",
                last.id,
                issue.version,
                c.cycle,
                None,
                retry_of=last.id,
                evidence_gap="repository capability evidence",
                capability_receipt=evidence.binding,
            )
        if start.detail.get("reply_receipt") and last.conclusion.get("reason") in {
            "stale_recovery",
            "json_validate_failed",
        }:
            from .recovery import ANSWER_HISTORY, answer_followup

            as_object = last.conclusion.get("reason") == "json_validate_failed"
            source, answers, selection_digest = await answer_followup(
                u, last, issue.version, c.cycle, Config(), format_only=as_object
            )
            return Plan(
                "reassessment",
                source,
                issue.version,
                c.cycle,
                None,
                retry_of=last.id,
                evidence_gap=ANSWER_HISTORY,
                reply_receipt=answers,
                report_receipt=None if as_object else selection_digest,
                format_receipt=selection_digest if as_object else None,
            )
        if (
            start.detail.get("stage") == "investigation"
            and rows
            and (
                (
                    last.conclusion.get("reason") == "request_too_large"
                    and all(
                        (a.decision or {}).get("action", {}).get("kind") == "ASK_USER"
                        for a in rows[:-1]
                    )
                )
                or (
                    last.status == "ESCALATED"
                    and last.conclusion.get("reason")
                    in {"invalid_decision", "json_validate_failed", "prior_failed_step"}
                    and (rows[0].decision or {}).get("action", {}).get("kind") == "ASK_USER"
                    and not any(
                        (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
                        and (a.decision or {}).get("action", {}).get("tool") != "conversation"
                        for a in rows
                    )
                )
            )
        ):
            from .recovery import ANSWER_HISTORY, answered_history

            reply_receipt = await answered_history(
                u, last, rows, issue.version, c.cycle, cfg.campaign, config=Config()
            )
            return Plan(
                "reassessment",
                last.id,
                issue.version,
                c.cycle,
                None,
                retry_of=last.id,
                evidence_gap=ANSWER_HISTORY,
                reply_receipt=reply_receipt,
            )
        if start.detail.get("stage") == "reassessment":
            from .recovery import (
                CLARIFIED,
                PROVISIONAL,
                READ_FORMAT,
                UNSENT,
                clarified_followup,
                escalated_read_followup,
                evidence_followup,
                provisional_followup,
                read_format_followup,
                unsent_followup,
            )

            if (
                last.status == "BUDGET_EXHAUSTED"
                and last.conclusion.get("reason") == "request_too_large"
            ):
                provisional = start.detail.get("evidence_gap") == UNSENT
                recover = provisional_followup if provisional else unsent_followup
                source, _, _ = await recover(u, last, rows, issue.version, c.cycle, cfg.campaign)
                return Plan(
                    "reassessment",
                    source,
                    issue.version,
                    c.cycle,
                    None,
                    retry_of=last.id,
                    evidence_gap=PROVISIONAL if provisional else UNSENT,
                )
            if last.status == "ESCALATED" or start.detail.get("evidence_gap") == CLARIFIED:
                if start.detail.get("evidence_gap") == READ_FORMAT:
                    gap, source = await escalated_read_followup(
                        u, last, rows, issue.version, c.cycle, cfg.campaign
                    )
                elif start.detail.get("evidence_gap") == CLARIFIED:
                    gap, source = await read_format_followup(
                        u, last, rows, issue.version, c.cycle, cfg.campaign
                    )
                elif last.conclusion.get("reason") == "stale_recovery":
                    gap, source = await clarified_followup(
                        u, last, rows, issue.version, c.cycle, cfg.campaign
                    )
                else:
                    if not rows or rows[-1].memory_version != await u.version():
                        raise Failure(409, "stale_continuation")
                    gap, source = await evidence_followup(
                        u, last, rows, issue.version, c.cycle, cfg.campaign
                    )
                return Plan(
                    "reassessment",
                    source,
                    issue.version,
                    c.cycle,
                    None,
                    retry_of=last.id,
                    evidence_gap=gap,
                )
            if (
                start.detail.get("evidence_gap")
                or last.status != "BUDGET_EXHAUSTED"
                or last.conclusion.get("reason") != "quota_wait_exhausted"
                or start.detail.get("retry_of")
                or not start.detail.get("prior")
                or len(rows) != 1
                or rows[0].status != "FAILED"
                or rows[0].decision is not None
                or rows[0].source_version != issue.version
                or rows[0].memory_version != await u.version()
                or not declined_format(rows[0].usage)
            ):
                raise Failure(409, "stale_continuation")
            return Plan(
                "reassessment",
                UUID(start.detail["prior"]),
                issue.version,
                c.cycle,
                None,
                retry_of=last.id,
            )
        if (
            last.status not in {"BUDGET_EXHAUSTED", "ESCALATED"}
            or last.conclusion.get("reason") not in {"request_too_large", "json_validate_failed"}
            or not rows
            or rows[-1].status != "FAILED"
            or rows[-1].decision is not None
            or rows[-1].source_version != issue.version
            or rows[-1].memory_version != await u.version()
            or not any(
                row.status == "SUCCEEDED"
                and (row.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
                for row in rows
            )
        ):
            raise Failure(409, "stale_continuation")
        return Plan("reassessment", last.id, issue.version, c.cycle, None)
    if last and last.status in ACTIVE:
        raise Failure(409, "active_run")
    if (
        (cfg.daily_retry_run or cfg.transport_retry_run)
        and last
        and last.status == "HANDOFF_REQUIRED"
    ):
        raise Failure(409, "select_authorized_specialist_campaign")
    if cfg.transport_retry_run and (
        not cfg.daily_retry_run
        or not last
        or last.id != cfg.transport_retry_run
        or last.status not in {"ESCALATED", "BUDGET_EXHAUSTED"}
    ):
        raise Failure(409, "review_outcome")
    if (
        cfg.daily_retry_run
        and not cfg.transport_retry_run
        and (not last or last.id != cfg.daily_retry_run or last.status != "BUDGET_EXHAUSTED")
    ):
        raise Failure(409, "review_outcome")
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
            if repair:
                from .continuation import continuation

                origin, source_refs = await continuation(
                    u, issue, last, start, terminal, repair, cfg.repair_profile
                )
                return Plan(
                    "engineering",
                    origin,
                    issue.version,
                    c.cycle,
                    cfg.repair_profile,
                    retry_of=last.id,
                    source_refs=source_refs,
                )
            label = str(last.disposition.get("label"))
            target = destination(label)
            if (
                last.status == "HANDOFF_REQUIRED"
                and start.detail["stage"] in {"investigation", "recovery", "reassessment"}
                and target
                and target == last.conclusion.get("destination")
                and last.disposition.get("committed")
                and last.disposition.get("evidence")
                and label == issue.classification
                and terminal
                and terminal.version == issue.version
            ):
                stage = target
            elif cfg.transport_retry_run == last.id:
                from .service import actions

                rows = await actions(u, last)
                review_failed = (
                    last.status == "ESCALATED"
                    and last.conclusion.get("reason") == "invented_citation"
                    and start.detail.get("decision_retry")
                )
                if review_failed or (
                    last.status == "BUDGET_EXHAUSTED"
                    and last.conclusion.get("reason") == "campaign_allocation"
                ):
                    version = await u.version()
                    if not (
                        cfg.recovery_run
                        and start.detail.get("transport_retry")
                        and start.detail.get("stage") == "recovery"
                        and start.detail.get("retry_of")
                        and start.detail.get("prior") == str(cfg.recovery_run)
                        and start.detail.get("campaign") == cfg.campaign
                        and start.detail.get("confirmed_version") == issue.version
                        and terminal
                        and terminal.version == issue.version
                        and not last.disposition
                        and rows
                        and (
                            (
                                review_failed
                                and len(rows) == 1
                                and rows[0].usage.get("error") == "invented_citation"
                                and rows[0].usage.get("checks", {}).get("action_family")
                                == "CLASSIFY"
                                and rows[0].usage.get("checks", {}).get("validation_phase")
                                == "independent_review"
                                and rows[0]
                                .usage.get("checks", {})
                                .get("independent_review_invoked")
                                is True
                            )
                            or (
                                not review_failed
                                and rows[0].status == "REJECTED"
                                and rows[0].observation.get("error") == "needs_review"
                                and (proposal := rows[0].decision)
                                and proposal["action"]["kind"] == "CLASSIFY"
                                and set(proposal["evidence"]).intersection(
                                    proposal["action"]["contradicts"]
                                )
                                and rows[-1].usage.get("checks", {}).get("sent") is False
                                and rows[-1].usage.get("error") == "campaign_allocation"
                            )
                        )
                        and rows[-1].status == "FAILED"
                        and not rows[-1].decision
                        and all(
                            a.source_version == issue.version and a.memory_version == version
                            for a in rows
                        )
                    ):
                        raise Failure(409, "review_outcome")
                    return Plan(
                        "recovery",
                        cfg.recovery_run,
                        issue.version,
                        c.cycle,
                        None,
                        retry_of=last.id,
                        transport_retry=True,
                        decision_retry=True,
                    )
                throttled = (
                    last.status == "ESCALATED" and last.conclusion.get("reason") == "rate_limit"
                )
                oversized = (
                    last.status == "BUDGET_EXHAUSTED"
                    and last.conclusion.get("reason") == "request_too_large"
                )
                if not (
                    cfg.recovery_run
                    and cfg.daily_retry_run
                    and cfg.campaign
                    and start.detail.get("campaign") == cfg.campaign
                    and start.detail.get("stage") == "recovery"
                    and start.detail.get("prior") == str(cfg.recovery_run)
                    and (
                        (
                            not oversized
                            and not throttled
                            and start.detail.get("daily_retry")
                            and start.detail.get("retry_of") == str(cfg.daily_retry_run)
                        )
                        or (
                            (oversized or throttled)
                            and start.detail.get("transport_retry")
                            and start.detail.get("retry_of")
                        )
                    )
                    and start.detail.get("confirmed_version") == issue.version
                    and terminal
                    and terminal.version == issue.version
                    and not last.disposition
                    and (
                        oversized
                        or throttled
                        or last.conclusion.get("reason") == "json_validate_failed"
                    )
                    and len(rows) == 2
                    and (
                        (
                            not oversized
                            and not throttled
                            and rows[0].status == "SUCCEEDED"
                            and (rows[0].decision or {}).get("action", {}).get("tool")
                            in {
                                "audit",
                                "dashboard",
                                "breakdown",
                                "productivity",
                                "eligibility",
                                "policies",
                            }
                            and rows[-1].usage.get("checks", {}).get("phase")
                            == "synthesize_observation"
                            and rows[-1].usage.get("error") == "json_validate_failed"
                        )
                        or (
                            oversized
                            and rows[0].status == "REJECTED"
                            and (rows[0].decision or {}).get("action", {}).get("kind") == "ESCALATE"
                            and rows[0].observation.get("error") == "unverified_resolution"
                            and rows[-1].usage.get("checks", {}).get("phase") == "prior_failure"
                            and rows[-1].usage.get("checks", {}).get("local_refusal")
                            == "request_too_large"
                            and rows[-1].usage.get("error") == "request_too_large"
                        )
                        or (
                            throttled
                            and rows[0].status == "SUCCEEDED"
                            and (rows[0].decision or {}).get("action", {}).get("tool") == "archive"
                            and rows[-1].usage.get("error") == "rate_limit"
                            and rows[-1].usage.get("checks", {}).get("pending_route")
                            == "observation"
                            and rows[-1].usage.get("checks", {}).get("sent") is True
                        )
                    )
                    and rows[-1].status == "FAILED"
                    and rows[-1].decision is None
                ):
                    raise Failure(409, "review_outcome")
                return Plan(
                    "recovery",
                    cfg.recovery_run,
                    issue.version,
                    c.cycle,
                    None,
                    retry_of=last.id,
                    transport_retry=True,
                )
            elif cfg.daily_retry_run == last.id:
                # The owner must review this exact terminal run. Keep the original
                # investigation as the evidence source, never the rejected decision.
                from .service import actions

                if not (
                    cfg.recovery_run
                    and cfg.campaign
                    and start.detail.get("prior") == str(cfg.recovery_run)
                    and start.detail.get("campaign") == cfg.campaign
                    and start.detail.get("stage") == "recovery"
                    and not start.detail.get("daily_retry")
                    and start.detail.get("retry_of")
                    == (str(cfg.recheck_run) if cfg.recheck_run else None)
                    and start.detail.get("confirmed_version") == issue.version
                    and last.status == "BUDGET_EXHAUSTED"
                    and last.conclusion.get("reason") == "daily_exhausted"
                    and not last.disposition
                    and terminal
                    and terminal.version == issue.version
                    and await u.db.scalar(
                        scoped(u, Progress)
                        .where(
                            Progress.run_id == last.id,
                            Progress.kind == "EVIDENCE_RECHECKED",
                            Progress.detail["prior"].as_string() == str(cfg.recovery_run),
                        )
                        .limit(1)
                    )
                ):
                    raise Failure(409, "review_outcome")
                rows = await actions(u, last)
                if len(rows) != 1 or rows[0].status != "FAILED" or rows[0].decision is not None:
                    raise Failure(409, "review_outcome")
                return Plan(
                    "recovery",
                    cfg.recovery_run,
                    issue.version,
                    c.cycle,
                    None,
                    retry_of=last.id,
                    daily_retry=True,
                )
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
    if repair or cfg.daily_retry_run:
        # A stale binding or a new ownership cycle must never start a fresh investigation.
        raise Failure(409, "review_outcome")
    profile = cfg.repair_profile if stage == "engineering" else None
    if stage == "engineering" and not profile:
        raise Failure(403, "repository_not_delegated")
    return Plan(stage, last.id if last else None, issue.version, c.cycle, profile)


def permitted(config: Config, cfg: Settings, org: UUID, issue: UUID) -> None:
    config.require_groq(org)
    if (repair := config.options.repair_link) and (
        repair.organization != org or repair.issue != issue
    ):
        raise Failure(403, "repair_link_required")
    if (window := config.options.decision_scope) and (
        window.organization != org
        or window.issue != issue
        or window.interrupted != cfg.transport_retry_run
    ):
        raise Failure(403, "decision_authorization")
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


def capacity(
    config: Config,
    repair: bool,
    recovery: bool = False,
    daily_retry: UUID | None = None,
    transport_retry: bool = False,
) -> None:
    ledger = Ledger(config.options)
    try:
        if daily_retry:
            if not recovery or repair or not config.organization:
                raise Failure(409, "review_outcome")
            ledger.recovery_preflight(config.organization, daily_retry, transport=transport_retry)
        elif repair:
            ledger.preflight(readonly=True)
            if config.options.protect_repair and config.organization and config.options.campaign:
                with ledger.snapshot() as db:
                    if ledger.engineering_review(db, config.organization) != "passed":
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


async def prepare(
    agent: "Runtime", cfg: Settings, consent: Payload | None = None
) -> tuple[Plan, str]:
    async with agent.store.transaction("dispatch_preview") as u:
        u.require(*STAFF)
        permitted(agent.config, cfg, u.org, u.issue)
        selection = await plan(u, cfg, agent.config.options.repair_link)
        if selection.decision_retry != bool(agent.config.options.decision_scope):
            raise Failure(403, "decision_authorization")
        if selection.stage == "recovery" and not agent.config.options.recovery_stop:
            raise Failure(409, "repair_budget")
        if selection.stage in {"engineering", "recovery"}:
            from resolveos.engineering.registry import approved

            approved(u)
        if selection.stage != "recovery" and agent.config.options.recovery_stop:
            raise Failure(409, "select_authorized_specialist_campaign")
        key = selection.binding(u, agent.config)
    await asyncio.to_thread(
        capacity,
        agent.config,
        selection.stage == "engineering",
        selection.stage == "recovery",
        selection.retry_of if selection.daily_retry or selection.transport_retry else None,
        selection.transport_retry,
    )
    ledger = Ledger(agent.config.options)
    try:
        with ledger.snapshot() as db:
            budget = ledger.allowance(db)
    except Blocked as exc:
        raise Failure(429, exc.code) from None
    except (sqlite3.Error, OSError):
        raise Failure(503, "accounting_unavailable") from None
    purposes = {
        "recovery": "Recheck prior observations and continue linked investigation",
        "investigation": "Investigate the reported issue",
        "capacity": f"Reauthorize a deferred unsent step on this build for {selection.prior}, subject to unchanged context and quota",
        "clarification": f"Reauthorize this build to continue {selection.prior} after the pending clarification is answered",
        "reassessment": f"Recheck authorized observations from {selection.prior} and continue the investigation",
        "product": "Develop product requirements",
        "engineering": "Investigate and verify a candidate repair",
    }
    if selection.stage == "engineering" and selection.retry_of:
        purposes["engineering"] = (
            f"Continue the accepted handoff after escalation {selection.retry_of} using current evidence and a fresh repair workspace"
        )
    if selection.source_refs:
        purposes["engineering"] = (
            f"Continue from {len(selection.source_refs)} revalidated source observations after {selection.retry_of}. "
            "Keep existing citations and use a fresh protected workspace. Admit reproduction first, then recheck capacity for each decision."
        )
    if selection.decision_retry:
        purposes["recovery"] = (
            f"Reassess the evidence and hand off once. This continuation allows up to {budget['stage_requests']} requests and {budget['stage_units']:,} reservation units, including one possible correction. Specialist execution needs a fresh preflight"
        )
    if selection.evidence_gap:
        purposes["reassessment"] = (
            f"Revalidate observations and investigate the missing {selection.evidence_gap} "
            f"after {selection.retry_of}. One investigation only. No approval or delivery."
        )
    if selection.capability_receipt:
        purposes["reassessment"] += (
            " Preserve the engineering escalation and the answered clarification. "
            "Limit additional tool use to read-only inspection of the approved snapshot."
        )
    if selection.reply_receipt:
        purposes["reassessment"] = (
            f"Continue {selection.prior} from verified answers after a failed decision. "
            "Recheck any conversation read. Use a read-only evidence selection before reasoning. "
            "Retain rejected steps and charges. No approval or delivery."
        )
    if selection.format_receipt:
        purposes["reassessment"] = (
            f"Correct the rejected format from {selection.retry_of} once in JSON Object Mode. "
            "Use the same model and revalidate the original answers and reads. "
            "Keep all charges and validation. No approval or delivery."
        )
    elif selection.report_receipt:
        purposes["reassessment"] = (
            f"Resume the exact validated report read from {selection.retry_of} that stopped "
            "before tool authorization. Recheck the answers and scope, then continue under "
            "the same campaign. No new selection, approval or delivery."
        )
    elif selection.checkpoint and selection.stage == "clarification":
        purposes["clarification"] = (
            f"Continue {selection.prior} after answering its pending question. "
            "Revalidate the same reads and stop on changed evidence. No approval or delivery."
        )
    elif selection.checkpoint and selection.stage == "capacity":
        purposes["capacity"] = (
            f"Recheck capacity now for the unsent report step {selection.retry_of} on "
            f"{selection.prior}. Limit tool selection to correcting the empty interval "
            "for the same day and population or escalating. Retain all charges, safety "
            "checks and subsequent admission limits. No approval or delivery."
        )
    elif selection.intake_receipt:
        purposes["investigation"] = (
            f"Continue {selection.prior} after rejected provider tool syntax. One read proposal "
            "with a narrower schema. Keep all prior charges, checks and refusals. No approval or delivery."
        )
    elif selection.checkpoint and selection.format_only:
        purposes["investigation"] = (
            f"Retire only the expired unsent format correction {selection.checkpoint[0]} "
            f"from {selection.prior}. Preserve the rejected charge. Use the original role "
            "with JSON Object Mode and local validation. No approval or delivery."
        )
    elif selection.checkpoint and selection.stage == "investigation":
        purposes["investigation"] = (
            f"Retire the expired first reservation {selection.checkpoint[0]} from {selection.prior}. "
            "Start once on identical input under the same campaign. No approval or delivery."
        )
    elif selection.checkpoint:
        purposes["reassessment"] = (
            f"Revalidate the saved evidence for unsent step {selection.checkpoint[0]} "
            f"from {selection.prior}. One new linked investigation in the same campaign. "
            "Retain the previous result and retire any expired reservation. No approval or delivery."
        )
    if consent is not None:
        consent.update(
            campaign=agent.config.options.campaign, purpose=purposes[selection.stage], **budget
        )
    return selection, digest(f"{key}/{budget}")


def repair_objective(profile: str, report: str, facts: Payload) -> Objective:
    """Translate the approved comparison, without inferring a code location or cause."""
    data = facts.get("comparison", {})
    if (
        facts.get("label") != "BUG"
        or not facts.get("committed")
        or not facts.get("evidence")
        or not all(k in data for k in ("scope", "definition", "observed", "expected", "basis"))
        or profile not in {"collection_dashboard", "date_boundary"}
    ):
        raise Failure(409, "verification_coverage_required")

    # Run.objective already holds the private report. The publication preview
    # must contain only the measured comparison, never raw user text or IDs.
    def measurement(key: str) -> str:
        values = data[key]
        if (
            not isinstance(values, (tuple, list))
            or len(values) != 2
            or any(type(v) is not int or v < 0 for v in values)
        ):
            raise Failure(409, "verification_coverage_required")
        return f"{values[0]:,} minor units across {values[1]:,} transactions"

    if not report.strip():
        raise Failure(409, "missing_objective")
    scope = data["scope"]
    window = (
        f"{scope.get('start', 'first record')} to {scope.get('end', 'last record')} (end exclusive)"
    )
    population = scope.get("agent_id") or "all agents"
    return Objective.model_validate(
        dict(
            profile=profile,
            scope=f"{window}, {population}",
            observed=f"Dashboard shows {measurement('observed')}",
            expected=f"Approved {data['basis']} payments total {measurement('expected')}",
        )
    )


async def submit(
    agent: "Runtime", data: Confirmation, *, operator_scope: str | None = None
) -> Payload:
    cfg = Settings()
    selection, key = await prepare(agent, cfg)
    if key != data.binding:
        raise Failure(409, "stale_dispatch")
    if operator_scope:
        selection = replace(selection, operator_scope=operator_scope)
    if selection.stage in {"clarification", "capacity"}:
        from resolveos.ops.generation import generation

        async with agent.store.transaction("reauthorize_clarification", write=True) as u:
            if (
                not selection.prior
                or selection != await plan(u, cfg)
                or agent.config.options.guard_backend != "local"
            ):
                raise Failure(409, "stale_continuation")
            current = await required(u)
            policy = generation(agent.config, cfg)
            if await u.db.scalar(
                scoped(u, Change).where(
                    Change.kind == "RESUME_CONFIRMED",
                    Change.detail["generation"].as_string() == policy,
                    Change.detail["interrupt"].as_string() == str(selection.retry_of),
                )
            ):
                raise Failure(409, "already_confirmed")
            recheck: Payload = {}
            if selection.stage == "capacity" and selection.checkpoint:
                job = await deferred_report(u, selection.prior, cfg, current.cycle)
                try:
                    await asyncio.to_thread(
                        Ledger(agent.config.options).require_unsent,
                        selection.prior,
                        selection.checkpoint[0],
                    )
                except Blocked as exc:
                    raise Failure(409, exc.code) from None
                # Wake the existing job for fresh admission. The original marker,
                # deadline, lease generation and every provider limit still apply.
                recheck = dict(previous_due=job.due.isoformat(), route="report_window")
                job.due = min(job.due, await clock(u.db))
            await record(
                u,
                current,
                "RESUME_CONFIRMED",
                "Owner confirmed continuation on this build",
                checkpoint=selection.stage,
                run=str(selection.prior),
                interrupt=str(selection.retry_of),
                campaign=cfg.campaign,
                generation=policy,
                **recheck,
                **({"evidence_digest": selection.checkpoint[1]} if selection.checkpoint else {}),
            )
        return dict(
            id=str(selection.prior),
            status="WAITING_FOR_INPUT" if selection.stage == "clarification" else "RUNNING",
            stage=selection.stage,
        )
    objective = None
    if selection.stage == "engineering":
        async with agent.store.transaction("dispatch_scope") as u:
            from resolveos.persistence.models import Message

            first = await u.db.scalar(u.scoped(Message).where(Message.sequence_number == 1))
            if not first or not cfg.repair_profile or len(first.content.strip()) < 8:
                raise Failure(409, "missing_objective")
            from .service import get_run

            if not selection.prior:
                raise Failure(409, "stale_handoff")
            origin = await get_run(u, selection.prior)
            objective = repair_objective(cfg.repair_profile, first.content, origin.disposition)
    rid = await agent.start(
        product=selection.stage == "product", engineering=objective, dispatch=selection
    )
    return dict(id=str(rid), status="QUEUED", stage=selection.stage)


async def schedule(
    u: Unit, r: Run, selection: Plan, campaign: str, generation: str | None = None
) -> None:
    from resolveos.ops.generation import REVISION, SOURCE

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
        **({"intake_receipt": selection.intake_receipt} if selection.intake_receipt else {}),
        **({"reply_receipt": selection.reply_receipt} if selection.reply_receipt else {}),
        **({"report_receipt": selection.report_receipt} if selection.report_receipt else {}),
        **({"format_receipt": selection.format_receipt} if selection.format_receipt else {}),
        **(
            {"capability_receipt": selection.capability_receipt}
            if selection.capability_receipt
            else {}
        ),
        **(
            {
                "unsent_action": str(selection.checkpoint[0]),
                "evidence_digest": selection.checkpoint[1],
            }
            if selection.checkpoint
            else {}
        ),
        confirmed_version=selection.version,
        source=SOURCE,
        operator_scope=selection.operator_scope,
        revision=REVISION,
        generation=generation,
        retry_of=str(selection.retry_of) if selection.retry_of else None,
        **({"source_refs": selection.source_refs} if selection.source_refs else {}),
        daily_retry=selection.daily_retry,
        transport_retry=selection.transport_retry,
        decision_retry=selection.decision_retry,
        evidence_gap=selection.evidence_gap,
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
        selection, key = await prepare(agent, Settings(), response)
    except Failure as exc:
        response["reason"] = exc.code
    else:
        response.update(reason=None, stage=selection.stage, binding=key)
    return response
