"""Recheck original live reads on an explicitly owner-bound recovery. Never copy a verdict."""

import asyncio
import json
from time import perf_counter
from uuid import UUID

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.flow.contracts import Settings
from resolveos.flow.core import required
from resolveos.flow.models import Change
from resolveos.memory.contracts import digest
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Message
from resolveos.product.repository import scoped

from .contracts import Ask, Call, Decision
from .gates import references
from .gateway import Config
from .intake import capacity, permitted, stamp
from .models import Action, Interrupt, Progress, Run
from .orchestration import enforce
from .routing import PROFILE, ROUTINE, SECONDARY, Task
from .service import actions, event, get_run
from .tools import Scope

CLARIFIED = "evidence after a confirmed clarification"
READ_FORMAT = "requester observation after a rejected response format"
READ_ESCALATION = "requester observation after an operator escalation"
UNSENT = "decision that exceeded the request size limit"
ANSWER_HISTORY = "first evidence read after answered questions"
PROVISIONAL = "evidence gap in a provisional finding"


def declined_read(step: Action) -> bool:
    """Only a provider-side tool-format rejection before the first decision."""
    checks = step.usage.get("checks", {})
    calls = step.usage.get("invocations", [])
    if len(calls) != 1:
        return False
    call = calls[0]
    return bool(
        step.step == 1
        and step.finished
        and step.status == "FAILED"
        and step.decision is None
        and step.observation.get("error") == "tool_use_failed"
        and checks.get("schema_revision") == "decision-v4"
        and checks.get("guard_backend") == "local"
        and checks.get("guard") == "passed"
        and checks.get("phase") == "routine_intake"
        and checks.get("validation_phase") == "provider"
        and checks.get("independent_review_invoked") is False
        and checks.get("provider_dispatched") is True
        and checks.get("sent") is True
        and checks.get("attempted") == 1
        and checks.get("provider_outcome") == "tool_use_failed"
        and call.get("task") == Task.CLASSIFY
        and call.get("model") == ROUTINE
        and call.get("status") == 400
        and call.get("outcome") == "tool_use_failed"
        and call.get("response_format") in {"json_schema", "json_object"}
        and call.get("attempt") == 0
        and call.get("id")
        and call.get("resolution") == str(step.run_id)
        and call.get("correlation") == str(step.id)
    )


async def read_receipt(u: Unit, previous: Run, cfg: Settings, config: Config) -> tuple[str, Action]:
    """Bind a single changed read contract. A sent request never becomes an unsent one."""
    from .quota import Blocked, Ledger
    from .unsent import checkpoint

    issue = await fetch(u.db, u.access, u.issue)
    case = await required(u)
    start = await stamp(u, previous.id)
    rows = await actions(u, previous)
    if (
        not start
        or start.cycle != case.cycle
        or start.detail.get("stage") != "investigation"
        or start.detail.get("confirmed_version") != issue.version
        or start.detail.get("intake_receipt")
        or not cfg.campaign
        or cfg.campaign != config.options.campaign
        or start.detail.get("campaign") != cfg.campaign
        or cfg.continuation_run != previous.id
        or config.provider != "groq_free"
        or config.options.guard_backend != "local"
        or previous.model != PROFILE
        or previous.actor_id != case.owner
        or case.owner != u.actor
        or previous.status != "ESCALATED"
        or previous.conclusion.get("reason") != "tool_use_failed"
        or previous.disposition
        or previous.plan
        or {"product", "repair"}.intersection(previous.capabilities)
        or previous.spend.get("calls") != 1
        or previous.spend.get("tools") != 0
        or len(rows) != 1
        or not declined_read(rows[0])
        or rows[0].actor_id != u.actor
        or rows[0].source_version != issue.version
        or rows[0].memory_version != await u.version()
        or config.options.targets(Task.CLASSIFY)[0] != ROUTINE
    ):
        raise Failure(409, "stale_continuation")
    step = rows[0]
    retries = 1
    if start.detail.get("unsent_action"):
        parent = await get_run(u, UUID(start.detail["prior"]))
        old = cfg.model_copy(
            update={
                "continuation_run": parent.id,
                "unsent_action": UUID(start.detail["unsent_action"]),
            }
        )
        proof = await checkpoint(u, parent, old, config, retired=True)
        if (
            proof.binding != start.detail["evidence_digest"]
            or parent.objective != previous.objective
            or parent.capabilities != previous.capabilities
        ):
            raise Failure(409, "stale_continuation")
        retries += len(proof.history)
    elif start.detail.get("prior"):
        raise Failure(409, "stale_continuation")
    if retries > min(previous.limits["retries"], config.options.retries):
        raise Failure(409, "retry_limit")
    call = step.usage["invocations"][0]
    try:
        await asyncio.to_thread(
            Ledger(config.options).require_format_receipt,
            previous.id,
            step.id,
            None,
            call["id"],
            ROUTINE,
            Task.CLASSIFY,
            call["outcome"],
        )
    except Blocked as exc:
        raise Failure(409, exc.code) from None
    proof_data = [
        start.detail,
        previous.id,
        previous.objective,
        previous.capabilities,
        step.id,
        step.usage,
        step.observation,
    ]
    return digest(json.dumps(proof_data, default=str, sort_keys=True)), step


def format_failure(last: Action, *, phase: str = "requester_observation") -> bool:
    """Only a provider format rejection before any decision can be retried."""
    checks = last.usage.get("checks", {})
    attempts = last.usage.get("invocations", [])
    return bool(
        last.status == "FAILED"
        and last.decision is None
        and checks.get("guard") == "passed"
        and checks.get("phase") == phase
        and checks.get("validation_phase") == "provider"
        and checks.get("provider_outcome") == "json_validate_failed"
        and checks.get("independent_review_invoked") is False
        and checks.get("action_family") is None
        and checks.get("safety_allow") is None
        and attempts
        and all(
            item.get("resolution") == str(last.run_id)
            and item.get("correlation") == str(last.id)
            and item.get("task") == "tool_selection"
            and item.get("response_format") == "json_schema"
            and item.get("status") == 400
            and item.get("outcome") == "json_validate_failed"
            for item in attempts
        )
    )


async def read_format_followup(
    u: Unit, last: Run, rows: list[Action], version: int, cycle: int, campaign: str | None
) -> tuple[str, UUID]:
    """Link a single object-mode correction to a rechecked, answered read."""
    start = await stamp(u, last.id)
    if (
        not start
        or not campaign
        or start.cycle != cycle
        or start.detail.get("stage") != "reassessment"
        or start.detail.get("evidence_gap") != CLARIFIED
        or start.detail.get("campaign") != campaign
        or start.detail.get("confirmed_version") != version - 1
        or not start.detail.get("retry_of")
        or last.model != PROFILE
        or last.actor_id != u.actor
        or last.disposition
        or last.status != "BUDGET_EXHAUSTED"
        or last.conclusion.get("reason") != "quota_wait_exhausted"
        or len(rows) != 2
        or not format_failure(rows[-1])
        or rows[-1].source_version != version
        or rows[-1].memory_version != await u.version()
        or not await confirmed_answer(u, last, rows[0], version)
    ):
        raise Failure(409, "stale_continuation")
    reply = await u.db.scalar(scoped(u, Interrupt).where(Interrupt.action_id == rows[0].id))
    if not reply or not await u.db.scalar(
        scoped(u, Change).where(
            Change.kind == "RESUME_CONFIRMED",
            Change.actor_id == u.actor,
            Change.cycle == cycle,
            Change.version == reply.version,
            Change.detail["run"].as_string() == str(last.id),
            Change.detail["campaign"].as_string() == campaign,
            Change.detail["interrupt"].as_string() == str(reply.id),
            Change.detail["checkpoint"].as_string() == "clarification",
        )
    ):
        raise Failure(409, "stale_continuation")
    prior = await get_run(u, UUID(start.detail["retry_of"]))
    _, source = await clarified_followup(
        u, prior, await actions(u, prior), version - 1, cycle, campaign, successor=reply
    )
    reads = [
        str(a.id)
        for a in await actions(u, await get_run(u, source))
        if a.status == "SUCCEEDED" and a.decision and a.decision["action"]["kind"] == "CALL_TOOL"
    ]
    checked = await u.db.scalars(
        scoped(u, Progress)
        .where(
            Progress.run_id == last.id,
            Progress.kind == "EVIDENCE_RECHECKED",
            Progress.detail["prior"].as_string() == str(source),
            Progress.detail["version"].as_integer() == version,
        )
        .order_by(Progress.sequence)
        .with_only_columns(Progress.detail["action"].as_string())
    )
    if str(source) != start.detail.get("prior") or list(checked) != reads:
        raise Failure(409, "stale_continuation")
    return READ_FORMAT, source


async def escalated_read_followup(
    u: Unit, last: Run, rows: list[Action], version: int, cycle: int, campaign: str | None
) -> tuple[str, UUID]:
    """Allow one owner-bound reassessment of a read that ended in an operator question."""
    start = await stamp(u, last.id)
    if (
        not start
        or not campaign
        or start.cycle != cycle
        or start.detail.get("stage") != "reassessment"
        or start.detail.get("evidence_gap") != READ_FORMAT
        or start.detail.get("campaign") != campaign
        or start.detail.get("confirmed_version") != version
        or not start.detail.get("retry_of")
        or last.actor_id != u.actor
        or last.model != PROFILE
        or last.disposition
        or last.status != "ESCALATED"
        or last.conclusion.get("reason") != "ESCALATE"
        or len(rows) != 1
        or rows[0].run_id != last.id
        or rows[0].source_version != version
        or rows[0].memory_version != await u.version()
        or not operator_read_hold(rows[0])
    ):
        raise Failure(409, "stale_continuation")
    prior = await get_run(u, UUID(start.detail["retry_of"]))
    _, source = await read_format_followup(
        u, prior, await actions(u, prior), version, cycle, campaign
    )
    if str(source) != start.detail.get("prior"):
        raise Failure(409, "stale_continuation")
    return READ_ESCALATION, source


def operator_read_hold(step: Action) -> bool:
    action = (step.decision or {}).get("action", {})
    checks = step.usage.get("checks", {})
    calls = step.usage.get("invocations", [])
    return bool(
        step.status == "SUCCEEDED"
        and action.get("kind") == "ESCALATE"
        and action.get("destination") == "operator"
        and action.get("next_step")
        and checks.get("phase") == "requester_observation"
        and checks.get("guard") == "passed"
        and checks.get("validation_phase") == "validated"
        and checks.get("action_family") == "ESCALATE"
        and checks.get("independent_review_invoked") is False
        and checks.get("safety_allow") is None
        and not step.usage.get("error")
        and len(calls) == 1
        and calls[0].get("resolution") == str(step.run_id)
        and calls[0].get("correlation") == str(step.id)
        and calls[0].get("task") == "tool_selection"
        and calls[0].get("response_format") == "json_object"
        and calls[0].get("status") == 200
        and calls[0].get("outcome") == "validated"
    )


async def confirmed_answer(
    u: Unit,
    run: Run,
    step: Action,
    version: int,
    *,
    successor: Interrupt | None = None,
    newer_answers: int | None = None,
) -> bool:
    """Bind one version increment to the latest answer and its exact question."""
    if (
        step.run_id != run.id
        or step.status != "SUCCEEDED"
        or step.source_version != version - 1
        or not step.decision
    ):
        return False
    decision = Decision.model_validate(step.decision)
    question = decision.action
    if not isinstance(question, Ask):
        return False
    enforce(decision, step.usage.get("checks", {}))
    reply = await u.db.scalar(
        scoped(u, Interrupt).where(
            Interrupt.run_id == run.id,
            Interrupt.action_id == step.id,
            Interrupt.actor_id == u.actor,
            Interrupt.category == "CLARIFICATION",
            Interrupt.status == "ANSWER",
            Interrupt.version == step.source_version,
        )
    )
    if (
        not reply
        or not reply.reply_id
        or reply.prompt != question.question
        or reply.key != question.key
        or reply.memory_version + 1
        != (successor.memory_version - 1 if successor else await u.version())
        or reply.binding
        != digest(f"{step.id}/{reply.version}/{reply.memory_version}/{question.model_dump_json()}")
    ):
        return False
    latest = await u.db.scalar(
        u.scoped(Message)
        .order_by(Message.sequence_number.desc())
        .offset(int(successor is not None) if newer_answers is None else newer_answers)
        .limit(1)
    )
    return bool(latest and latest.id == reply.reply_id and latest.actor_user_id == u.actor)


async def clarified_followup(
    u: Unit,
    last: Run,
    rows: list[Action],
    version: int,
    cycle: int,
    campaign: str | None,
    *,
    successor: Interrupt | None = None,
) -> tuple[str, UUID]:
    """Recover a terminal stale-version stop only after one answered evidence request."""
    origin = await stamp(u, last.id)
    if (
        not campaign
        or not origin
        or origin.cycle != cycle
        or origin.detail.get("stage") != "reassessment"
        or origin.detail.get("campaign") != campaign
        or origin.detail.get("confirmed_version") != version - 1
        or origin.detail.get("evidence_gap") != "requester evidence"
        or not origin.detail.get("retry_of")
        or not origin.detail.get("prior")
        or last.actor_id != u.actor
        or last.model != PROFILE
        or last.status != "ESCALATED"
        or last.conclusion.get("reason") != "stale_recovery"
        or last.disposition
        or len(rows) != 1
        or not await confirmed_answer(u, last, rows[0], version, successor=successor)
    ):
        raise Failure(409, "stale_continuation")
    previous = await get_run(u, UUID(origin.detail["retry_of"]))
    prior = await get_run(u, UUID(origin.detail["prior"]))
    if await evidence_followup(
        u, previous, await actions(u, previous), version - 1, cycle, campaign
    ) != ("requester evidence", prior.id):
        raise Failure(409, "stale_continuation")
    reads = [
        (str(prior.id), str(a.id), a.decision["action"]["tool"], a.source_version)
        for a in await actions(u, prior)
        if a.status == "SUCCEEDED" and a.decision and a.decision["action"]["kind"] == "CALL_TOOL"
    ]
    receipts = await u.db.scalars(
        scoped(u, Progress)
        .where(Progress.run_id == last.id, Progress.kind == "EVIDENCE_RECHECKED")
        .order_by(Progress.sequence)
        .with_only_columns(Progress.detail)
    )
    if (
        not reads
        or any(row[-1] != version - 1 for row in reads)
        or reads
        != [(item["prior"], item["action"], item["name"], item["version"]) for item in receipts]
    ):
        raise Failure(409, "stale_continuation")
    return CLARIFIED, prior.id


async def evidence_followup(
    u: Unit, last: Run, rows: list[Action], version: int, cycle: int, campaign: str | None
) -> tuple[str, UUID]:
    """One fresh observation step after a failed reassessment, never a verdict replay."""
    from .intake import declined_format

    origin = await stamp(u, last.id)
    if (
        not campaign
        or not origin
        or origin.cycle != cycle
        or origin.detail.get("stage") != "reassessment"
        or origin.detail.get("campaign") != campaign
        or origin.detail.get("evidence_gap")
        or not origin.detail.get("prior")
        or last.actor_id != u.actor
        or last.model != PROFILE
        or last.disposition
        or last.status != "ESCALATED"
        or not rows
        or rows[-1].source_version != version
        or any(a.status not in {"SUCCEEDED", "REJECTED"} for a in rows[:-1])
        or any(
            a.status == "REJECTED" and a.observation.get("error") != "redundant_question"
            for a in rows[:-1]
        )
    ):
        raise Failure(409, "stale_continuation")
    prior = await get_run(u, UUID(origin.detail["prior"]))
    initial = await stamp(u, prior.id)
    if (
        not initial
        or initial.cycle != cycle
        or initial.detail.get("stage") != "investigation"
        or initial.detail.get("campaign") != campaign
        or prior.actor_id != u.actor
        or prior.model != PROFILE
        or prior.disposition
        or prior.status not in {"BUDGET_EXHAUSTED", "ESCALATED"}
        or prior.conclusion.get("reason") not in {"request_too_large", "json_validate_failed"}
    ):
        raise Failure(409, "stale_continuation")
    final = rows[-1]
    checks = final.usage.get("checks", {})
    calls = final.usage.get("invocations", [])
    if (
        len(calls) != 1
        or calls[0].get("status") != 200
        or checks.get("guard") != "passed"
        or checks.get("sent") is not True
        or checks.get("independent_review_invoked") is not False
    ):
        raise Failure(409, "stale_continuation")
    if (
        last.conclusion.get("reason") == "invalid_decision"
        and origin.detail.get("confirmed_version") == version
        and origin.detail.get("retry_of")
        and len(rows) == 1
        and final.status == "FAILED"
        and final.decision is None
        and checks.get("phase") == "scoped_classification"
        and checks.get("validation_phase") == "schema"
        and calls[0].get("outcome") == "invalid_decision"
        and calls[0].get("task") == "classification"
        and calls[0].get("response_format") == "json_object"
    ):
        failed = await get_run(u, UUID(origin.detail["retry_of"]))
        link = await stamp(u, failed.id)
        rejected = await actions(u, failed)
        if (
            link
            and link.cycle == cycle
            and link.detail.get("stage") == "reassessment"
            and link.detail.get("campaign") == campaign
            and link.detail.get("prior") == str(prior.id)
            and not link.detail.get("retry_of")
            and failed.actor_id == u.actor
            and failed.status == "BUDGET_EXHAUSTED"
            and failed.conclusion.get("reason") == "quota_wait_exhausted"
            and len(rejected) == 1
            and declined_format(rejected[0].usage)
            and {
                (a.decision or {}).get("action", {}).get("tool")
                for a in await actions(u, prior)
                if a.status == "SUCCEEDED"
                and (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
            }
            == {"productivity", "archive"}
        ):
            return "requester evidence", prior.id
    # The repeated register read can depend on a superseded trace. Only use
    # the independent original with a recheck receipt at the current version.
    scoped = [
        a
        for a in rows[:-1]
        if a.status == "SUCCEEDED"
        and a.source_version == version
        and (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
    ]
    if (
        not origin.detail.get("retry_of")
        and last.conclusion.get("reason") == "ESCALATE"
        and final.status == "SUCCEEDED"
        and final.decision
        and checks.get("phase") == "policy_observation"
        and calls[0].get("task") == "tool_selection"
        and calls[0].get("outcome") == "validated"
        and scoped
        and all(a.decision and a.decision["action"]["tool"] == "policies" for a in scoped)
        and not any((a.decision or {}).get("action", {}).get("tool") == "eligibility" for a in rows)
    ):
        d = Decision.model_validate(final.decision)
        enforce(d, checks)
        if (
            d.action.kind == "ESCALATE"
            and d.action.destination != "operator"
            and any(a.id in d.evidence for a in scoped)
        ):
            originals = [
                a
                for a in await actions(u, prior)
                if a.status == "SUCCEEDED"
                and (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
            ]
            if len(originals) != 1:
                raise Failure(409, "stale_continuation")
            source = originals[0]
            if (
                source.id in d.evidence
                and source.source_version == origin.detail.get("confirmed_version")
                and source.decision
                and source.decision["action"]["tool"] == "policies"
                and not source.decision["evidence"]
                and all(
                    same_observation(source.observation["data"], a.observation["data"])
                    for a in scoped
                )
                and await register_receipt(u, last.id, source, version)
            ):
                return "eligibility observation", prior.id
    raise Failure(409, "stale_continuation")


def unsent_size_failure(a: Action, *, synthesis: bool = False) -> bool:
    checks = a.usage.get("checks", {})
    return bool(
        a.status == "FAILED"
        and not a.decision
        and a.usage.get("error") == "request_too_large"
        and a.usage.get("invocations") == []
        and checks.get("guard") == "passed"
        and checks.get("sent") is False
        and checks.get("local_refusal") == "request_too_large"
        and checks.get("provider_dispatched") is False
        and checks.get("independent_review_invoked") is False
        and checks.get("attempted") == 0
        and (
            checks.get("phase") == "synthesize_observation"
            if synthesis
            else checks.get("phase") in {"scoped_classification", "reconcile_history"}
        )
    )


def stopped_clarification(rows: list[Action], reason: str) -> bool:
    """Only pre-decision response failures or a local stop after a rejected repeat."""
    if len(rows) < 2:
        return False
    last = rows[-1]
    checks = last.usage.get("checks", {})
    calls = last.usage.get("invocations")
    if (
        last.status != "FAILED"
        or not last.finished
        or last.decision is not None
        or last.observation.get("error") != reason
        or checks.get("guard_backend") != "local"
        or checks.get("guard") != "passed"
        or checks.get("independent_review_invoked") is not False
    ):
        return False
    if reason == "prior_failed_step":
        previous = rows[-2]
        return bool(
            previous.status == "REJECTED"
            and previous.observation.get("error") == "redundant_question"
            and (previous.decision or {}).get("action", {}).get("kind") == "ASK_USER"
            and checks.get("phase") == "prior_failure"
            and checks.get("attempted") == 0
            and checks.get("provider_dispatched") is False
            and calls == []
        )
    if not calls or len(calls) != 1:
        return False
    call = calls[0]
    return bool(
        checks.get("sent") is True
        and checks.get("provider_dispatched") is True
        and checks.get("attempted") == 1
        and checks.get("phase") == "clarification"
        and checks.get("provider_outcome") == call.get("outcome") == reason
        and call.get("attempt") == 0
        and call.get("model") == ROUTINE
        and call.get("task") == Task.CLARIFY
        and call.get("response_format") == "json_schema"
        and (
            (reason == "json_validate_failed" and call.get("status") == 400)
            or (
                reason == "invalid_decision"
                and call.get("status") == 200
                and checks.get("schema_errors")
                in (["summary/string_too_long"], ["action.expected/string_too_long"])
            )
        )
    )


async def answered_history(
    u: Unit,
    prior: Run,
    rows: list[Action],
    version: int,
    cycle: int,
    campaign: str | None,
    *,
    successor: Interrupt | None = None,
    config: Config | None = None,
) -> str | None:
    """Bind complete answers and, where present, the exact failed selection journal."""
    from .quota import Blocked, Ledger

    start = await stamp(u, prior.id)
    questions = rows[:-1]
    reason = prior.conclusion.get("reason", "")
    receipt = None
    if prior.status == "ESCALATED":
        if (
            config is None
            or config.provider != "groq_free"
            or config.options.campaign != campaign
            or config.options.guard_backend != "local"
            or not campaign
            or not start
            or start.detail.get("retry_of")
            or start.detail.get("prior")
            or prior.plan
            or {"repair", "product"}.intersection(prior.capabilities)
            or prior.spend["retries"] >= min(prior.limits["retries"], config.options.retries)
            or not stopped_clarification(rows, reason)
            or any(
                a.actor_id != u.actor or a.run_id != prior.id or not a.finished or a.step != i
                for i, a in enumerate(rows, 1)
            )
        ):
            raise Failure(409, "stale_continuation")
        if reason == "prior_failed_step":
            repeat = questions.pop()
            enforce(Decision.model_validate(repeat.decision), repeat.usage.get("checks", {}))
            if repeat.source_version != version or repeat.memory_version != rows[-1].memory_version:
                raise Failure(409, "stale_continuation")
        if (
            questions
            and (questions[-1].decision or {}).get("action", {}).get("tool") == "conversation"
        ):
            read = questions.pop()
            if (
                read.status != "SUCCEEDED"
                or read.source_version != version
                or read.memory_version != rows[-1].memory_version
                or read.observation.get("truncated")
                or not isinstance(read.observation.get("data"), dict)
            ):
                raise Failure(409, "stale_continuation")
            enforce(Decision.model_validate(read.decision), read.usage.get("checks", {}))
        try:
            await asyncio.to_thread(
                Ledger(config.options).check_journal,
                prior.id,
                {a.id: a.usage.get("invocations", []) for a in rows},
            )
        except Blocked as exc:
            raise Failure(409, exc.code) from None
        receipt = digest(
            json.dumps(
                [
                    prior.id,
                    prior.objective,
                    prior.capabilities,
                    prior.spend,
                    [(a.id, a.status, a.decision, a.observation, a.usage) for a in rows],
                ],
                sort_keys=True,
                default=str,
            )
        )
    elif (
        prior.status != "BUDGET_EXHAUSTED"
        or reason != "request_too_large"
        or not rows
        or not unsent_size_failure(rows[-1])
    ):
        raise Failure(409, "stale_continuation")
    if (
        not start
        or not campaign
        or start.cycle != cycle
        or start.detail.get("campaign") != campaign
        or start.detail.get("stage") != "investigation"
        or prior.actor_id != u.actor
        or prior.model != PROFILE
        or prior.disposition
        or not 1 <= len(questions) <= 8
        or rows[-1].source_version != version
        or (successor is not None and successor.version != version)
        or rows[-1].memory_version
        != (successor.memory_version - 1 if successor else await u.version())
        or start.detail.get("confirmed_version") != version - len(questions)
    ):
        raise Failure(409, "stale_continuation")
    # A renewed answer belongs to the current run, beyond the prior journal.
    # Check the original answers at their original version and message offsets.
    newer = int(successor is not None)
    for offset, step in enumerate(reversed(questions)):
        if not await confirmed_answer(
            u, prior, step, version - offset, successor=successor, newer_answers=offset + newer
        ):
            raise Failure(409, "stale_continuation")
        successor = await u.db.scalar(scoped(u, Interrupt).where(Interrupt.action_id == step.id))
        if not successor:
            raise Failure(409, "stale_continuation")
    return receipt


async def provisional_followup(
    u: Unit, last: Run, rows: list[Action], version: int, cycle: int, campaign: str | None
) -> tuple[UUID, list[Action], int]:
    """A provisional finding is history, never authority to commit a classification."""
    link = await stamp(u, last.id)
    if (
        not link
        or not campaign
        or link.cycle != cycle
        or link.detail.get("campaign") != campaign
        or link.detail.get("stage") != "reassessment"
        or link.detail.get("evidence_gap") != UNSENT
        or link.detail.get("confirmed_version") != version
        or last.actor_id != u.actor
        or last.model != PROFILE
        or last.status != "BUDGET_EXHAUSTED"
        or last.conclusion.get("reason") != "request_too_large"
        or len(rows) != 2
        or not unsent_size_failure(rows[-1])
        or any(a.source_version != version or a.run_id != last.id for a in rows)
        or rows[-1].memory_version != await u.version()
        or rows[0].status != "SUCCEEDED"
        or not rows[0].decision
        or rows[0].observation.get("data") != last.disposition
        or last.disposition.get("certainty") != "PROVISIONAL"
        or last.disposition.get("committed") is not False
        or not last.disposition.get("missing")
    ):
        raise Failure(409, "stale_continuation")
    decision = Decision.model_validate(rows[0].decision)
    if decision.action.kind != "CLASSIFY":
        raise Failure(409, "stale_continuation")
    enforce(decision, rows[0].usage.get("checks", {}))
    stopped = await get_run(u, UUID(link.detail["retry_of"]))
    result = await unsent_followup(u, stopped, await actions(u, stopped), version, cycle, campaign)
    if str(result[0]) != link.detail.get("prior"):
        raise Failure(409, "stale_continuation")
    return result


async def archive_replies(
    u: Unit,
    run: Run,
    start: Change,
    rows: list[Action],
    version: int,
    *,
    current: bool,
    successor: Interrupt | None = None,
) -> list[Action]:
    """Only carry immutable archive reads across a contiguous set of bound answers."""
    from resolveos.ops.generation import generation

    base = start.detail["confirmed_version"]
    if (
        not 1 <= version - base <= 2
        or start.detail.get("evidence_gap")
        or start.detail.get("retry_of")
    ):
        raise Failure(409, "stale_recovery")
    for offset, v in enumerate(reversed(range(base, version)), start=int(successor is not None)):
        turns = [a for a in rows if a.source_version == v]
        if not turns or not await confirmed_answer(
            u, run, turns[-1], v + 1, successor=successor, newer_answers=offset
        ):
            raise Failure(409, "stale_recovery")
        answer = await u.db.scalar(scoped(u, Interrupt).where(Interrupt.action_id == turns[-1].id))
        if not answer:
            raise Failure(409, "stale_recovery")
        renewal = await u.db.scalar(
            scoped(u, Change)
            .where(
                Change.kind == "RESUME_CONFIRMED",
                Change.actor_id == u.actor,
                Change.cycle == start.cycle,
                Change.version == v,
                Change.detail["checkpoint"].as_string() == "clarification",
                Change.detail["run"].as_string() == str(run.id),
                Change.detail["interrupt"].as_string() == str(answer.id),
                Change.detail["campaign"].as_string() == start.detail["campaign"],
            )
            .order_by(Change.sequence.desc())
            .limit(1)
        )
        if not renewal or (
            current
            and not successor
            and renewal.detail.get("generation") != generation(Config(), Settings())
        ):
            raise Failure(409, "stale_recovery")
        successor = answer
    reads = [
        a
        for a in rows
        if a.source_version < version
        and a.status == "SUCCEEDED"
        and (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
    ]
    if not reads or any(
        a.source_version != base or not a.decision or a.decision["action"]["tool"] != "archive"
        for a in reads
    ):
        raise Failure(409, "unsupported_recheck")
    return reads


async def unsent_followup(
    u: Unit,
    last: Run,
    rows: list[Action],
    version: int,
    cycle: int,
    campaign: str | None,
    *,
    successor: Interrupt | None = None,
) -> tuple[UUID, list[Action], int]:
    """One fresh owner decision after an unsent limit refusal. No nested retries."""
    link = await stamp(u, last.id)
    if (
        not link
        or not campaign
        or link.cycle != cycle
        or link.detail.get("campaign") != campaign
        or link.detail.get("stage") != "reassessment"
        or last.actor_id != u.actor
        or last.model != PROFILE
        or last.disposition
        or last.status != "BUDGET_EXHAUSTED"
        or last.conclusion.get("reason") != "request_too_large"
        or not rows
        or rows[-1].source_version != version
        or rows[-1].memory_version
        != (successor.memory_version - 1 if successor else await u.version())
        or (
            successor is not None
            and (link.detail.get("evidence_gap") or successor.version != version)
        )
        or not unsent_size_failure(rows[-1])
    ):
        raise Failure(409, "stale_continuation")
    source = UUID(link.detail["prior"])
    if link.detail.get("evidence_gap") == READ_ESCALATION:
        prior = await get_run(u, UUID(link.detail["retry_of"]))
        _, bound = await escalated_read_followup(
            u, prior, await actions(u, prior), version, cycle, campaign
        )
        reads = rows[:-1]
        if (
            source != bound
            or link.detail.get("confirmed_version") != version
            or not reads
            or len(reads) > 4
            or any(
                a.source_version != version
                or a.status != "SUCCEEDED"
                or (a.decision or {}).get("action", {}).get("tool") not in {"issue", "archive"}
                for a in reads
            )
        ):
            raise Failure(409, "stale_continuation")
        return source, reads, version - 2
    reads = await archive_replies(
        u, last, link, rows[:-1], version, current=False, successor=successor
    )
    return source, reads, link.detail["confirmed_version"]


async def register_receipt(u: Unit, run: UUID, source: Action, version: int) -> bool:
    return bool(
        await u.db.scalar(
            select(Progress.id).where(
                Progress.organization_id == u.org,
                Progress.issue_id == u.issue,
                Progress.run_id == run,
                Progress.kind == "EVIDENCE_RECHECKED",
                Progress.detail["version"].as_integer() == version,
                Progress.detail["action"].as_string() == str(source.id),
                Progress.detail["prior"].as_string() == str(source.run_id),
                Progress.detail["name"].as_string() == "policies",
            )
        )
    )


def pending_report(rows: list[Action]) -> Action:
    """Only a validated public read stopped before tool authorization can be carried."""
    from .orchestration import check_day, empty_report
    from .screening import high_risk, mandatory

    if len(rows) != 2:
        raise Failure(409, "stale_continuation")
    first, proposed = rows
    scope = empty_report(
        dict(status=first.status, decision=first.decision, observation=first.observation)
    )
    if (
        not scope
        or proposed.status != "REJECTED"
        or proposed.observation.get("error") != "stale_recovery"
        or proposed.fingerprint is not None
        or not proposed.decision
        or first.usage["checks"].get("phase") != "answered_clarification"
        or proposed.usage["checks"].get("phase") != "report_window"
    ):
        raise Failure(409, "stale_continuation")
    for row in rows:
        checks = row.usage["checks"]
        calls = row.usage.get("invocations", [])
        if (
            len(calls) != 1
            or calls[0].get("status") != 200
            or calls[0].get("task") != Task.SELECT
            or calls[0].get("model") != ROUTINE
            or calls[0].get("outcome") != "validated"
            or checks.get("guard_backend") != "local"
            or checks.get("validation_phase") != "validated"
            or checks.get("safety_allow") is False
        ):
            raise Failure(409, "stale_continuation")
        enforce(Decision.model_validate(row.decision), checks)
    decision = Decision.model_validate(proposed.decision)
    if (
        not isinstance(decision.action, Call)
        or decision.evidence
        or high_risk(decision)
        or mandatory(decision)
    ):
        raise Failure(409, "stale_continuation")
    check_day(decision.action, scope)
    return proposed


def rejected_selection(rows: list[Action]) -> bool:
    """Allow one object-mode correction only for a single pre-decision format failure."""
    if len(rows) != 1 or not format_failure(rows[0], phase="answered_clarification"):
        return False
    row = rows[0]
    checks = row.usage["checks"]
    calls = row.usage["invocations"]
    return bool(
        row.observation.get("error") == "json_validate_failed"
        and row.fingerprint is None
        and checks.get("guard_backend") == "local"
        and checks.get("sent") is True
        and checks.get("provider_dispatched") is True
        and checks.get("attempted") == 1
        and len(calls) == 1
        and calls[0].get("model") == ROUTINE
        and calls[0].get("attempt") == 0
    )


async def answer_followup(
    u: Unit, stopped: Run, version: int, cycle: int, config: Config, *, format_only: bool
) -> tuple[UUID, str, str]:
    """Reconcile one failed post-answer selection against answers, journal and ledger."""
    from .planner import visibility
    from .quota import Blocked, Ledger
    from .service import bound

    stamp_row = await stamp(u, stopped.id)
    campaign = config.options.campaign
    rows = await actions(u, stopped)
    memory = await u.version()
    if (
        not stamp_row
        or not campaign
        or stamp_row.actor_id != u.actor
        or stamp_row.cycle != cycle
        or stamp_row.detail.get("campaign") != campaign
        or stamp_row.detail.get("stage") != "reassessment"
        or stamp_row.detail.get("confirmed_version") != version
        or stamp_row.detail.get("evidence_gap") != ANSWER_HISTORY
        or stamp_row.detail.get("report_receipt")
        or stamp_row.detail.get("format_receipt")
        or not stamp_row.detail.get("reply_receipt")
        or stamp_row.detail.get("prior") != stamp_row.detail.get("retry_of")
        or stopped.status != "ESCALATED"
        or stopped.conclusion.get("reason")
        != ("json_validate_failed" if format_only else "stale_recovery")
        or stopped.model != PROFILE
        or stopped.actor_id != u.actor
        or stopped.disposition
        or stopped.plan
        or any(
            a.run_id != stopped.id
            or a.actor_id != u.actor
            or a.step != step
            or not a.finished
            or a.source_version != version
            or a.memory_version != memory
            for step, a in enumerate(rows, 1)
        )
    ):
        raise Failure(409, "stale_continuation")
    if format_only:
        if not rejected_selection(rows) or stopped.spend["retries"] >= min(
            stopped.limits["retries"], config.options.retries
        ):
            raise Failure(409, "stale_continuation")
        proposed = rows[0]
    else:
        proposed = pending_report(rows)
    parent = await get_run(u, UUID(stamp_row.detail["prior"]))
    original = await answered_history(
        u, parent, await actions(u, parent), version, cycle, campaign, config=config
    )
    if (
        not original
        or original != stamp_row.detail["reply_receipt"]
        or parent.objective != stopped.objective
        or parent.capabilities != stopped.capabilities
    ):
        raise Failure(409, "stale_continuation")
    ctx = await bound(u, stopped, config.crm_organization)
    events = list(
        await u.db.scalars(
            scoped(u, Progress).where(
                Progress.run_id == stopped.id,
                Progress.detail["action"].as_string() == str(proposed.id),
            )
        )
    )
    waits = [e for e in events if e.kind == "CAPACITY_WAIT"]
    if format_only and any(e.kind in {"DECISION", "TOOL_AUTHORIZED"} for e in events):
        raise Failure(409, "stale_continuation")
    if not format_only and (
        len(waits) != 1
        or waits[0].detail.get("visibility") != visibility(u, ctx, config)
        or not any(e.kind == "DECISION" for e in events)
        or any(e.kind == "TOOL_AUTHORIZED" for e in events)
        or not await u.db.scalar(
            scoped(u, Change).where(
                Change.kind == "RESUME_CONFIRMED",
                Change.cycle == cycle,
                Change.actor_id == u.actor,
                Change.version == version,
                Change.detail["campaign"].as_string() == campaign,
                Change.detail["run"].as_string() == str(stopped.id),
                Change.detail["interrupt"].as_string() == str(proposed.id),
                Change.detail["route"].as_string() == "report_window",
            )
        )
    ):
        raise Failure(409, "stale_continuation")
    try:
        await asyncio.to_thread(
            Ledger(config.options).check_journal,
            stopped.id,
            {a.id: a.usage["invocations"] for a in rows},
        )
    except Blocked as exc:
        raise Failure(409, exc.code) from None
    return (
        parent.id,
        original,
        digest(
            json.dumps(
                [original, stopped.id, proposed.id, proposed.decision, proposed.usage, memory],
                sort_keys=True,
                default=str,
            )
        ),
    )


def capacity_authorized(target: str, wait: dict[str, object], rows: list[Action]) -> bool:
    """Bind the same renewal across reservation, proposal execution and later reads."""
    if wait:
        return wait.get("action") == target
    # The executor checks authorization *before* starting the proposed tool.
    return any(
        str(a.id) == target
        and (
            a.status == "SUCCEEDED"
            or (a is rows[-1] and a.status == "PROPOSED" and a.decision is not None)
        )
        for a in rows
    )


def same_observation(before: dict[str, object], current: dict[str, object]) -> bool:
    # Only transport UUIDs on two successful API responses may differ.
    if "request_id" in before or "request_id" in current:
        for item in (before, current):
            if item.get("status") != 200 or not isinstance(item.get("request_id"), str):
                return False
            try:
                UUID(str(item["request_id"]))
            except ValueError:
                return False
        before = {k: v for k, v in before.items() if k != "request_id"}
        current = {k: v for k, v in current.items() if k != "request_id"}
    return json.dumps(before, sort_keys=True) == json.dumps(current, sort_keys=True)


async def rechecked(
    u: Unit, run: Run, ctx: Scope, config: Config, *, first: bool = False
) -> list[Action]:
    if run.model != PROFILE:
        return []
    dispatched = await stamp(u, run.id)
    if not dispatched or dispatched.detail.get("stage") not in {"recovery", "reassessment"}:
        return []
    reassessing = dispatched.detail.get("stage") == "reassessment"
    if not reassessing and not config.options.recovery_stop:
        raise Failure(409, "repair_budget")
    cfg = Settings()
    permitted(config, cfg, u.org, u.issue)
    if receipt := dispatched.detail.get("capability_receipt"):
        from .unsent import capability_evidence, refresh_history

        held = await get_run(u, UUID(dispatched.detail["prior"]))
        start = await stamp(u, held.id)
        if (
            not start
            or not reassessing
            or dispatched.cycle != start.cycle
            or dispatched.detail["campaign"] != cfg.campaign
            or run.actor_id != u.actor
            or run.capabilities != held.capabilities
            or dispatched.detail["confirmed_version"]
            != (await fetch(u.db, u.access, u.issue)).version
        ):
            raise Failure(409, "stale_recovery")
        inventory = await capability_evidence(u, held, start, cfg, config)
        if receipt != inventory.binding:
            raise Failure(409, "stale_recovery")
        return await refresh_history(
            u, run, ctx, inventory, dispatched.detail["confirmed_version"], first
        )
    if dispatched.detail.get("unsent_action"):
        from .unsent import revalidate

        return await revalidate(u, run, ctx, dispatched, cfg, config, first=first)
    prior = await get_run(u, UUID(dispatched.detail["prior"]))
    original = await stamp(u, prior.id)
    case = await required(u)
    issue = await fetch(u.db, u.access, u.issue)
    checks = dispatched.detail
    # Carry reads across a repeated reply or one explicitly renewed question.
    # The current issue version still needs fresh matching receipts below.
    repeated = False
    successor = None
    if (
        reassessing
        and cfg.continuation_run == run.id
        and not first
        and issue.version == checks["confirmed_version"] + 1
    ):
        from .clarifications import repeats

        prior_reply = await u.db.scalar(
            scoped(u, Interrupt)
            .where(
                Interrupt.run_id == prior.id,
                Interrupt.category == "CLARIFICATION",
                Interrupt.status == "ANSWER",
            )
            .order_by(Interrupt.created_at.desc())
            .limit(1)
        )
        reply = await u.db.scalar(
            scoped(u, Interrupt).where(
                Interrupt.run_id == run.id,
                Interrupt.version == checks["confirmed_version"],
                Interrupt.category == "CLARIFICATION",
                Interrupt.status == "ANSWER",
            )
        )
        if (
            prior_reply
            and reply
            and prior_reply.actor_id == reply.actor_id == u.actor
            and repeats(prior_reply.prompt, reply.prompt)
            and prior_reply.reply_id
            and reply.reply_id
        ):
            before_msg = await u.db.scalar(
                u.scoped(Message).where(Message.id == prior_reply.reply_id)
            )
            after_msg = await u.db.scalar(u.scoped(Message).where(Message.id == reply.reply_id))
            repeated = bool(
                before_msg
                and after_msg
                and before_msg.content == after_msg.content
                and before_msg.actor_user_id == after_msg.actor_user_id
                and before_msg.sequence_number + 1 == after_msg.sequence_number
            )
        if reply and checks.get("evidence_gap") in {CLARIFIED, UNSENT, ANSWER_HISTORY}:
            from resolveos.ops.generation import generation

            renewal = await u.db.scalar(
                scoped(u, Change).where(
                    Change.kind == "RESUME_CONFIRMED",
                    Change.actor_id == u.actor,
                    Change.cycle == case.cycle,
                    Change.version == reply.version,
                    Change.detail["checkpoint"].as_string() == "clarification",
                    Change.detail["run"].as_string() == str(run.id),
                    Change.detail["interrupt"].as_string() == str(reply.id),
                    Change.detail["campaign"].as_string() == cfg.campaign,
                    Change.detail["generation"].as_string() == generation(config, cfg),
                )
            )
            turns = [a for a in await actions(u, run) if a.source_version == reply.version]
            if (
                not renewal
                or not turns
                or (checks.get("evidence_gap") == CLARIFIED and len(turns) != 1)
                or not await confirmed_answer(u, run, turns[-1], issue.version)
            ):
                raise Failure(409, "stale_recovery")
            successor = reply
    extra: list[Action] = []
    read_version = checks["confirmed_version"]
    if (
        reassessing
        and cfg.continuation_run == run.id
        and not first
        and issue.version > read_version
        and not checks.get("evidence_gap")
        and not checks.get("retry_of")
        and not repeated
    ):
        extra = await archive_replies(
            u, run, dispatched, await actions(u, run), issue.version, current=True
        )
    renewed = repeated or successor is not None or bool(extra)
    corrected = reassessing and bool(checks.get("retry_of"))
    gap = checks.get("evidence_gap")
    resumed_answers = False
    if (
        gap == ANSWER_HISTORY
        and checks.get("reply_receipt")
        and cfg.continuation_run == run.id
        and not first
        and not successor
        and issue.version == read_version
    ):
        from resolveos.ops.generation import generation

        # Owner reauthorization targets the waiting run. Its evidence is still
        # bound to the original parent and is reconciled again below.
        confirmation = await u.db.scalar(
            scoped(u, Change)
            .where(
                Change.kind == "RESUME_CONFIRMED",
                Change.actor_id == u.actor,
                Change.version == read_version,
                Change.cycle == case.cycle,
                Change.detail["checkpoint"].as_string() == "capacity",
                Change.detail["run"].as_string() == str(run.id),
                Change.detail["campaign"].as_string() == cfg.campaign,
                Change.detail["generation"].as_string() == generation(config, cfg),
            )
            .order_by(Change.sequence.desc())
            .limit(1)
        )
        if confirmation:
            target = confirmation.detail["interrupt"]
            waiting = run.conclusion.get("capacity_wait", {})
            resumed_answers = capacity_authorized(target, waiting, await actions(u, run))
    if gap:
        if not corrected:
            raise Failure(409, "stale_recovery")
        stopped = await get_run(u, UUID(checks["retry_of"]))
        history = await actions(u, stopped)
        if gap == ANSWER_HISTORY:
            expected_run = prior.id
            if checks.get("report_receipt") or checks.get("format_receipt"):
                if checks.get("report_receipt") and checks.get("format_receipt"):
                    raise Failure(409, "stale_recovery")
                source, answers, proof = await answer_followup(
                    u,
                    stopped,
                    read_version,
                    case.cycle,
                    config,
                    format_only=bool(checks.get("format_receipt")),
                )
                if (source, answers, proof) != (
                    prior.id,
                    checks["reply_receipt"],
                    checks.get("report_receipt") or checks["format_receipt"],
                ):
                    raise Failure(409, "stale_recovery")
                expected_run = stopped.id
                history = await actions(u, prior)
            if (
                stopped.id != expected_run
                or cfg.continuation_run
                != (run.id if successor or resumed_answers else expected_run)
                or not reassessing
                or config.options.guard_backend != "local"
                or dispatched.cycle != case.cycle
                or case.owner != u.actor
                or checks["campaign"] != cfg.campaign
                or checks["confirmed_version"] != issue.version - int(successor is not None)
            ):
                raise Failure(409, "stale_recovery")
            receipt = await answered_history(
                u,
                prior,
                history,
                read_version,
                case.cycle,
                cfg.campaign,
                successor=successor,
                config=config,
            )
            if receipt != checks.get("reply_receipt") or (
                receipt
                and (
                    run.actor_id != prior.actor_id
                    or prior.capabilities != run.capabilities
                    or prior.objective != run.objective
                )
            ):
                raise Failure(409, "stale_recovery")
            has_read = any(
                (a.decision or {}).get("action", {}).get("tool") == "conversation" for a in history
            )
            if not successor and not has_read:
                return []
            # Current-run reads need rechecking only after another answer changes
            # the issue version. The prior conversation is checked separately.
            extra = [
                a
                for a in await actions(u, run)
                if successor is not None
                and a.source_version == read_version
                and a.status == "SUCCEEDED"
                and (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
            ]
            if (not extra and not has_read) or any(
                (a.decision or {})["action"]["tool"] not in {"archive", "issue"} for a in extra
            ):
                raise Failure(409, "unsupported_recheck")
            origin = (gap, prior.id)
        elif gap == UNSENT:
            source, extra, read_version = await unsent_followup(
                u,
                stopped,
                history,
                checks["confirmed_version"],
                case.cycle,
                cfg.campaign,
                successor=successor,
            )
            origin = (gap, source)
        elif gap == PROVISIONAL:
            source, extra, read_version = await provisional_followup(
                u, stopped, history, checks["confirmed_version"], case.cycle, cfg.campaign
            )
            origin = (gap, source)
        elif gap == READ_ESCALATION:
            origin = await escalated_read_followup(
                u, stopped, history, checks["confirmed_version"], case.cycle, cfg.campaign
            )
        elif gap == READ_FORMAT:
            origin = await read_format_followup(
                u, stopped, history, checks["confirmed_version"], case.cycle, cfg.campaign
            )
        elif gap == CLARIFIED:
            origin = await clarified_followup(
                u,
                stopped,
                history,
                checks["confirmed_version"],
                case.cycle,
                cfg.campaign,
                successor=successor,
            )
        else:
            origin = await evidence_followup(
                u, stopped, history, checks["confirmed_version"], case.cycle, cfg.campaign
            )
        if (gap, prior.id) != origin:
            raise Failure(409, "stale_recovery")
    elif corrected:
        from .intake import declined_format

        interrupted = await get_run(u, UUID(checks["retry_of"]))
        link = await stamp(u, interrupted.id)
        rejected = await actions(u, interrupted)
        if (
            not link
            or link.cycle != case.cycle
            or link.detail.get("stage") != "reassessment"
            or link.detail.get("campaign") != cfg.campaign
            or link.detail.get("prior") != str(prior.id)
            or link.detail.get("retry_of")
            or interrupted.status != "BUDGET_EXHAUSTED"
            or interrupted.conclusion.get("reason") != "quota_wait_exhausted"
            or len(rejected) != 1
            or not declined_format(rejected[0].usage)
        ):
            raise Failure(409, "stale_recovery")
    if (
        not original
        or original.cycle != case.cycle
        or dispatched.cycle != case.cycle
        or original.detail.get("stage") != "investigation"
        or not original.detail.get("campaign")
        or original.detail["campaign"] != cfg.campaign
        or checks["campaign"] != cfg.campaign
        or (not renewed and issue.version != checks["confirmed_version"])
        or case.owner != u.actor
        or (
            not renewed
            and not resumed_answers
            and (cfg.continuation_run if reassessing else cfg.recovery_run)
            != (UUID(checks["retry_of"]) if corrected else prior.id)
        )
        or prior.model != PROFILE
        or (
            reassessing
            and (
                config.options.guard_backend != "local"
                or prior.status not in {"BUDGET_EXHAUSTED", "ESCALATED"}
                or (
                    prior.conclusion.get("reason")
                    not in {"request_too_large", "json_validate_failed"}
                    and not (gap == ANSWER_HISTORY and checks.get("reply_receipt"))
                )
            )
        )
        or (
            not reassessing
            and (
                prior.status != "ESCALATED"
                or prior.conclusion.get("reason") != "json_validate_failed"
            )
        )
        or prior.disposition.get("committed")
    ):
        raise Failure(409, "stale_recovery")
    if bool(checks.get("decision_retry")) != bool(config.options.decision_scope):
        raise Failure(409, "decision_authorization")
    if checks.get("transport_retry"):
        if not cfg.transport_retry_run or checks.get("retry_of") != str(cfg.transport_retry_run):
            raise Failure(409, "stale_recovery")
        if first:
            await asyncio.to_thread(capacity, config, False, True, cfg.transport_retry_run, True)
    if checks.get("daily_retry"):
        if not cfg.daily_retry_run or checks.get("retry_of") != str(cfg.daily_retry_run):
            raise Failure(409, "stale_recovery")
        if first:
            await asyncio.to_thread(capacity, config, False, True, cfg.daily_retry_run)
    original_rows = await actions(u, prior)
    if (
        not original_rows
        or not reassessing
        and not any(
            item.get("model") == SECONDARY
            and item.get("task") == "verification"
            and item.get("outcome") == "json_validate_failed"
            for item in original_rows[-1].usage.get("invocations", [])
        )
    ):
        raise Failure(409, "missing_verifier_receipt")
    policy_action = None
    if checks.get("transport_retry") and cfg.transport_retry_run:
        interrupted = await get_run(u, cfg.transport_retry_run)
        if checks.get("decision_retry"):
            # Follow the previously authorized search behind the rejected decision.
            # Preserve the unsuccessful follow-up search in its original journal.
            link = await stamp(u, interrupted.id)
            if interrupted.conclusion.get("reason") == "invented_citation":
                if (
                    not link
                    or not link.detail.get("decision_retry")
                    or link.cycle != case.cycle
                    or link.detail.get("prior") != str(prior.id)
                    or link.detail.get("campaign") != cfg.campaign
                    or link.detail.get("confirmed_version") != issue.version
                    or interrupted.disposition
                ):
                    raise Failure(409, "stale_recovery")
                interrupted = await get_run(u, UUID(link.detail["retry_of"]))
                link = await stamp(u, interrupted.id)
            if (
                not link
                or link.cycle != case.cycle
                or link.detail.get("campaign") != cfg.campaign
                or link.detail.get("prior") != str(prior.id)
                or not link.detail.get("transport_retry")
                or link.detail.get("confirmed_version") != issue.version
                or interrupted.disposition
                or interrupted.conclusion.get("reason") != "campaign_allocation"
            ):
                raise Failure(409, "stale_recovery")
            interrupted = await get_run(u, UUID(link.detail["retry_of"]))
            if interrupted.conclusion.get("reason") != "rate_limit":
                raise Failure(409, "stale_recovery")
        if interrupted.conclusion.get("reason") == "rate_limit":
            linked = await stamp(u, interrupted.id)
            items = await actions(u, interrupted)
            if (
                not linked
                or linked.cycle != case.cycle
                or linked.detail.get("prior") != str(prior.id)
                or linked.detail.get("campaign") != cfg.campaign
                or len(items) != 2
                or items[0].status != "SUCCEEDED"
                or items[0].source_version != issue.version
                or not items[0].decision
            ):
                raise Failure(409, "stale_recovery")
            policy_action = items[0]
            original_rows.append(policy_action)
    receipts = list(
        await u.db.scalars(
            select(Progress.detail)
            .where(
                Progress.organization_id == u.org,
                Progress.issue_id == u.issue,
                Progress.run_id == run.id,
                Progress.kind == "EVIDENCE_RECHECKED",
            )
            .order_by(Progress.sequence)
        )
    )
    if renewed:
        receipts = [e for e in receipts if e.get("version") == issue.version]
    if extra:
        original_rows.extend(extra)
    rows: list[Action] = []
    for a in original_rows:
        if not a.decision or a.status != "SUCCEEDED" or not a.finished:
            continue
        d = Decision.model_validate(a.decision)
        call = d.action
        if not isinstance(call, Call):
            continue
        if reassessing and call.tool == "archive":
            policy_action = a
        if a is policy_action and call.tool != "archive":
            raise Failure(409, "unsupported_recheck")
        issue_read = (
            gap in {UNSENT, PROVISIONAL, ANSWER_HISTORY} and a in extra and call.tool == "issue"
        )
        conversation = (
            gap == ANSWER_HISTORY
            and checks.get("reply_receipt")
            and a.run_id == prior.id
            and call.tool == "conversation"
        )
        if (
            call.tool
            not in {
                "dashboard",
                "breakdown",
                "audit",
                "policies",
                "eligibility",
                "productivity",
            }
            and a is not policy_action
            and not issue_read
            and not conversation
        ):
            raise Failure(409, "unsupported_recheck")
        tool, args = ctx.authorize(call)
        # Each offset is justified by exact question bindings and recheck
        # receipts above. Other version changes always invalidate the read.
        turns_since_read = {CLARIFIED: 1, READ_FORMAT: 2, READ_ESCALATION: 2}.get(gap or "", 0)
        current = a.source_version == read_version - turns_since_read
        if gap in {UNSENT, PROVISIONAL} and a in extra:
            current = a.source_version in {read_version, checks["confirmed_version"]}
        if gap == "eligibility observation" and call.tool == "policies":
            current = await register_receipt(
                u, UUID(checks["retry_of"]), a, checks["confirmed_version"]
            )
        if (
            not current
            or not tool.idempotent
            or tool.operation
            != (
                "messages"
                if conversation
                else "issue"
                if issue_read
                else "archive"
                if a is policy_action
                else "crm"
            )
            or (a is policy_action and not reassessing and not getattr(args, "policy", False))
            or a.observation.get("truncated")
        ):
            raise Failure(409, "stale_recovery")
        # The user approved replay of these exact reads. Revalidate the original
        # decision digest, dependency chain, screening and safety before each lookup.
        enforce(d, a.usage.get("checks", {}))
        references(d.evidence, rows)
        rows.append(a)
        if not receipts and (first or renewed):
            if run.spend["tools"] >= run.limits["tools"]:
                raise Failure(429, "tool_limit")
            run.spend = run.spend | {"tools": run.spend["tools"] + 1}
            await event(
                u, run, "RECHECK_AUTHORIZED", prior=str(a.run_id), action=str(a.id), name=tool.name
            )
            started = perf_counter()
            try:
                result = await tool.execute(ctx, args)
            except TimeoutError:
                raise Failure(504, "recheck_timeout") from None
            before = a.observation.get("data")
            if (
                result.truncated
                or not isinstance(before, dict)
                or not same_observation(before, result.data)
            ):
                raise Failure(409, "changed_evidence")
            await event(
                u,
                run,
                "EVIDENCE_RECHECKED",
                version=issue.version,
                prior=str(a.run_id),
                action=str(a.id),
                name=tool.name,
                previous_request_id=before.get("request_id"),
                current_request_id=result.data.get("request_id"),
                duration_ms=round(1000 * (perf_counter() - started), 2),
            )
    if not rows or (
        (receipts or not (first or renewed))
        and [(e["prior"], e["action"]) for e in receipts]
        != [(str(a.run_id), str(a.id)) for a in rows]
    ):
        raise Failure(409, "incomplete_recovery")
    return [row for row in rows if row.run_id != run.id]
