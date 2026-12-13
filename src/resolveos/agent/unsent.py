"""Single-use, owner-bound continuation of a provably unsent investigation step."""

import asyncio
import json
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.flow.contracts import Settings
from resolveos.flow.core import required
from resolveos.flow.models import Change, Job
from resolveos.flow.queue import cancel
from resolveos.memory.contracts import digest
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Message
from resolveos.product.repository import scoped

from .contracts import Ask, Call, Decision, Spend
from .gates import references
from .gateway import Config
from .intake import Plan, stamp
from .models import Action, Interrupt, Progress, Run
from .orchestration import enforce
from .quota import Blocked, Ledger
from .recovery import (
    ANSWER_HISTORY,
    PROVISIONAL,
    UNSENT,
    answered_history,
    confirmed_answer,
    provisional_followup,
    same_observation,
    unsent_followup,
    unsent_size_failure,
)
from .routing import PROFILE, Task
from .service import actions, bound, capacity_window_open, end, event, get_run, now
from .tools import Scope


@dataclass(frozen=True)
class Evidence:
    binding: str
    history: list[Action]


def require(valid: object) -> None:
    if not valid:
        raise Failure(409, "stale_unsent_step")


def expired(run: Run, action: Action, campaign: str | None, *, retired: bool) -> bool:
    wait = run.conclusion.get("capacity_wait", {})
    checks = action.usage.get("checks", {})
    return bool(
        wait
        and run.waiting_since
        and wait.get("campaign") == campaign
        and wait.get("reason") in {"daily_exhausted", "minute_exhausted", "provider_limit"}
        and wait.get("action") == str(action.id)
        and wait.get("step") == action.step
        and type(wait.get("defer_seconds")) is int
        and 0 < wait["defer_seconds"] <= 86401
        and not capacity_window_open(run, wait)
        and action.status == ("CANCELLED" if retired else "RESERVED")
        and run.status == ("CANCELLED" if retired else "RUNNING")
        and (not retired or run.conclusion.get("reason") == "expired_unsent_step")
        and action.decision is None
        and action.usage.get("invocations") == []
        and checks.get("sent") is False
        and checks.get("guard") == "passed"
        and checks.get("provider_dispatched") is False
        and checks.get("independent_review_invoked") is False
        and checks.get("attempted") == 0
    )


async def reservation(u: Unit, run: Run, cycle: int, campaign: str | None, *, lock: bool) -> Job:
    query = scoped(u, Job).where(
        Job.run_id == run.id, Job.kind == "RESUME", Job.state.in_(("PENDING", "RETRY", "RUNNING"))
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    rows = list(await u.db.scalars(query))
    require(len(rows) == 1)
    job = rows[0]
    require(
        job.state == "RETRY"
        and job.error == "capacity_wait"
        and not job.worker
        and job.actor_id == u.actor
        and job.cycle == cycle
        and job.campaign == campaign
        and job.due < now()
    )
    return job


async def retire_expired(u: Unit, selection: Plan) -> None:
    """Called under the dispatch write lock. Rollback also restores the prior reservation."""
    if not selection.prior or not selection.checkpoint:
        raise Failure(409, "stale_unsent_step")
    parent = await get_run(u, selection.prior)
    if parent.status != "RUNNING":
        return
    action = (await actions(u, parent))[-1]
    cfg = Settings()
    require(
        action.id == selection.checkpoint[0]
        and expired(parent, action, cfg.campaign, retired=False)
    )
    job = await reservation(u, parent, selection.cycle, cfg.campaign, lock=True)
    await cancel(u, job, "expired_unsent_step")
    action.status = "CANCELLED"
    action.finished = now()
    await end(
        u,
        parent,
        "CANCELLED",
        "expired_unsent_step",
        capacity_wait=parent.conclusion["capacity_wait"],
    )
    await u.db.flush()


def synthesis_reads(parent: Run, rows: list[Action]) -> bool:
    """Only resume an unsent synthesis after a bounded set of complete reads."""
    if (
        parent.status != "BUDGET_EXHAUSTED"
        or parent.conclusion.get("reason") != "request_too_large"
        or parent.disposition
        or not 2 <= len(rows) <= 4
        or not unsent_size_failure(rows[-1], synthesis=True)
    ):
        return False
    last = rows[-1]
    for step, a in enumerate(rows, 1):
        if (
            a.run_id != parent.id
            or a.actor_id != parent.actor_id
            or a.step != step
            or a.source_version != last.source_version
            or a.memory_version != last.memory_version
        ):
            return False
        if a is last:
            continue
        action = (a.decision or {}).get("action", {})
        if (
            a.status != "SUCCEEDED"
            or not a.finished
            or action.get("kind") != "CALL_TOOL"
            or action.get("tool") not in {"dashboard", "archive"}
            or a.observation.get("truncated") is not False
            or a.observation.get("error")
            or not isinstance(a.observation.get("data"), dict)
        ):
            return False
    return True


def initial_wait(parent: Run, rows: list[Action], campaign: str, *, retired: bool) -> bool:
    """A fresh owner decision can replace one unused first reservation only."""
    if len(rows) != 1:
        return False
    a = rows[0]
    checks = a.usage.get("checks", {})
    return bool(
        a.step == 1
        and a.run_id == parent.id
        and a.actor_id == parent.actor_id
        and not parent.plan
        and not parent.disposition
        and parent.spend == Spend().model_dump(mode="json")
        and checks.get("guard_backend") == "local"
        and expired(parent, a, campaign, retired=retired)
        and checks.get("local_refusal") == parent.conclusion["capacity_wait"]["reason"]
    )


def rejected_intake(parent: Run, rows: list[Action], campaign: str, *, retired: bool) -> bool:
    """The intake was attempted, but the following transport correction was not."""
    if len(rows) != 2:
        return False
    rejected, pending = rows
    calls = rejected.usage.get("invocations", [])
    if len(calls) != 1:
        return False
    call = calls[0]
    checks = rejected.usage.get("checks", {})
    return bool(
        rejected.step == 1
        and pending.step == 2
        and rejected.actor_id == pending.actor_id == parent.actor_id
        and rejected.run_id == pending.run_id == parent.id
        and rejected.source_version == pending.source_version
        and rejected.memory_version == pending.memory_version
        and not parent.disposition
        and not parent.plan
        and parent.spend.get("calls") == parent.spend.get("retries") == 1
        and parent.spend.get("tools") == 0
        and rejected.status == "REJECTED"
        and rejected.finished
        and rejected.decision is None
        and rejected.observation.get("error") == "format_retry"
        and checks.get("guard") == "passed"
        and checks.get("guard_backend") == "local"
        and checks.get("independent_review_invoked") is False
        and checks.get("attempted") == 1
        and checks.get("sent") is False
        and checks.get("local_refusal") in {"minute_exhausted", "daily_exhausted", "provider_limit"}
        and checks.get("pending_task") == call.get("task")
        and call.get("task") in {Task.CLASSIFY, Task.CLARIFY, Task.SELECT, Task.REASON}
        and call.get("response_format") == "json_schema"
        and call.get("status") == 400
        and call.get("outcome")
        in {"json_validate_failed", "unsupported_schema", "response_format", "tool_use_failed"}
        and call.get("correlation") == str(rejected.id)
        and call.get("resolution") == str(parent.id)
        and call.get("attempt") == 0
        and call.get("id")
        and pending.usage.get("checks", {}).get("guard_backend") == "local"
        and expired(parent, pending, campaign, retired=retired)
        and pending.usage["checks"].get("local_refusal")
        == parent.conclusion["capacity_wait"]["reason"]
    )


async def checkpoint(
    u: Unit, parent: Run, cfg: Settings, config: Config, *, retired: bool = False
) -> Evidence:
    """Bind the journal, current issue version and confirmed replies, never a prior verdict."""
    case = await required(u)
    issue = await fetch(u.db, u.access, u.issue)
    origin = await stamp(u, parent.id)
    if not origin:
        raise Failure(409, "stale_unsent_step")
    meta = origin.detail
    gap = meta.get("evidence_gap")
    rows = await actions(u, parent)
    initial = meta.get("stage") == "investigation"
    inventory = bool(meta.get("capability_receipt")) and gap == "repository capability evidence"
    correction = initial and len(rows) == 2
    require(
        rows
        and cfg.continuation_run == parent.id
        and cfg.unsent_action == rows[-1].id
        and parent.actor_id == case.owner == u.actor
        and parent.model == PROFILE
        and not {"repair", "product"}.intersection(parent.capabilities)
        and not parent.disposition.get("committed")
        and origin.cycle == case.cycle
        and (initial or meta.get("stage") == "reassessment")
        and (not meta.get("unsent_action") or correction)
        and cfg.campaign
        and meta.get("campaign") == cfg.campaign == config.options.campaign
        and config.options.guard_backend == "local"
        and config.provider == "groq_free"
        and (gap is None if initial else inventory or gap in {PROVISIONAL, UNSENT, ANSWER_HISTORY})
    )
    last = rows[-1]
    version = issue.version
    require(last.source_version == version and last.memory_version == await u.version())
    try:
        ledger = Ledger(config.options)
        if correction:
            require(cfg.campaign and rejected_intake(parent, rows, cfg.campaign, retired=retired))
            call = rows[0].usage["invocations"][0]
            require(call["model"] == config.options.targets(Task(call["task"]))[0])
            await asyncio.to_thread(
                ledger.require_format_receipt,
                parent.id,
                rows[0].id,
                last.id,
                call["id"],
                call["model"],
                call["task"],
                call["outcome"],
            )
        else:
            await asyncio.to_thread(ledger.require_unsent, parent.id, last.id, initial=initial)
    except Blocked as exc:
        raise Failure(409, exc.code) from None
    if initial:
        from .planner import build, visibility

        campaign = cfg.campaign
        if not campaign:
            raise Failure(409, "stale_unsent_step")
        require(meta["confirmed_version"] == version)
        if not correction:
            require(
                not meta.get("prior")
                and not meta.get("retry_of")
                and initial_wait(parent, rows, campaign, retired=retired)
            )
        if not retired:
            await reservation(u, parent, case.cycle, campaign, lock=False)
        wait = parent.conclusion["capacity_wait"]
        scope = await bound(u, parent, config.crm_organization)
        original = await build(scope, parent, rows[:-1], config, last.id)
        if (
            visibility(u, scope, config) != wait["visibility"]
            or digest(original.inputs) != wait["context"]
        ):
            raise Failure(409, "stale_capacity_context")
        proof = [parent.id, last.id, version, last.memory_version, wait, last.usage]
        if correction:
            proof.extend([rows[0].id, rows[0].usage, rows[0].observation])
        return Evidence(digest(json.dumps(proof, default=str, sort_keys=True)), rows[:-1])
    prior = await get_run(u, UUID(meta["prior"]))
    if inventory:
        return await inventory_checkpoint(u, parent, prior, origin, rows, version, cfg, config)
    prior_rows = await actions(u, prior)
    inherited: list[Action] = []
    format_wait = gap == ANSWER_HISTORY and parent.status in {"RUNNING", "CANCELLED"}
    if format_wait:
        require(
            expired(parent, last, cfg.campaign, retired=retired)
            and meta["confirmed_version"] == version
            and len(rows) == 2
            and rows[0].status == "REJECTED"
            and rows[0].decision is None
            and rows[0].observation.get("error") == "format_retry"
            and rows[0].source_version == version
            and rows[0].memory_version == last.memory_version
            and len(rows[0].usage.get("invocations", [])) == 1
            and rows[0].usage["invocations"][0].get("status") == 400
            and rows[0].usage["invocations"][0].get("task")
            in {Task.SELECT, Task.CLASSIFY, Task.REASON, Task.CLARIFY}
        )
        if not retired:
            await reservation(u, parent, case.cycle, cfg.campaign, lock=False)
        await answered_history(u, prior, prior_rows, version, case.cycle, cfg.campaign)
    elif gap == ANSWER_HISTORY:
        require(
            meta["confirmed_version"] == version
            and meta.get("retry_of") == str(prior.id)
            and synthesis_reads(parent, rows)
        )
        await answered_history(u, prior, prior_rows, version, case.cycle, cfg.campaign)
    else:
        require(
            parent.status == "BUDGET_EXHAUSTED"
            and unsent_size_failure(last)
            and parent.conclusion.get("reason") == "request_too_large"
        )
        stopped = await get_run(u, UUID(meta["retry_of"]))
        stopped_rows = await actions(u, stopped)
        if gap == PROVISIONAL:
            require(
                meta["confirmed_version"] == version
                and len(rows) >= 3
                and parent.disposition.get("certainty") == "PROVISIONAL"
                and parent.disposition.get("committed") is False
                and rows[-2].observation.get("data") == parent.disposition
                and (rows[-2].decision or {}).get("action", {}).get("kind") == "CLASSIFY"
            )
            source, extra, _ = await provisional_followup(
                u, stopped, stopped_rows, version, case.cycle, cfg.campaign
            )
        else:
            require(
                len(rows) >= 2
                and meta["confirmed_version"] == version - 1
                and await confirmed_answer(u, parent, rows[-2], version)
            )
            reply = await u.db.scalar(
                scoped(u, Interrupt).where(Interrupt.action_id == rows[-2].id)
            )
            if not reply:
                raise Failure(409, "stale_unsent_step")
            require(
                await u.db.scalar(
                    scoped(u, Change).where(
                        Change.kind == "RESUME_CONFIRMED",
                        Change.actor_id == u.actor,
                        Change.cycle == case.cycle,
                        Change.version == reply.version,
                        Change.detail["checkpoint"].as_string() == "clarification",
                        Change.detail["run"].as_string() == str(parent.id),
                        Change.detail["interrupt"].as_string() == str(reply.id),
                        Change.detail["campaign"].as_string() == cfg.campaign,
                    )
                )
            )
            source, extra, _ = await unsent_followup(
                u, stopped, stopped_rows, version - 1, case.cycle, cfg.campaign, successor=reply
            )
        require(source == prior.id)
        inherited = [
            a
            for a in prior_rows + extra
            if a.status == "SUCCEEDED"
            and (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
        ]
        receipts = list(
            await u.db.scalars(
                select(Progress.detail)
                .where(
                    Progress.organization_id == u.org,
                    Progress.issue_id == u.issue,
                    Progress.run_id == parent.id,
                    Progress.kind == "EVIDENCE_RECHECKED",
                )
                .order_by(Progress.sequence)
            )
        )
        require(
            inherited
            and [(x["prior"], x["action"]) for x in receipts if x.get("version") == version]
            == [(str(a.run_id), str(a.id)) for a in inherited]
        )
    history = inherited + rows[:-1]
    for index, a in enumerate(history):
        if format_wait:
            continue
        require(a.status == "SUCCEEDED" and a.finished and a.decision)
        decision = Decision.model_validate(a.decision)
        enforce(decision, a.usage.get("checks", {}))
        references(decision.evidence, history[:index])
        if isinstance(decision.action, Call):
            allowed = (
                {"archive", "dashboard"}
                if gap == ANSWER_HISTORY
                else {"productivity", "archive", "issue", "repo_search"}
            )
            require(decision.action.tool in allowed and not a.observation.get("truncated"))
        else:
            require(a is rows[-2] and decision.action.kind in {"CLASSIFY", "ASK_USER"})
    from .planner import build, visibility

    ctx = await bound(u, parent, config.crm_organization)
    access = visibility(u, ctx, config)
    original = await build(ctx, parent, history, config, last.id)
    context = digest(original.inputs)
    if format_wait:
        wait = parent.conclusion["capacity_wait"]
        if access != wait["visibility"] or context != wait["context"]:
            raise Failure(409, "stale_capacity_context")
    payload = [
        access,
        context,
        parent.id,
        last.id,
        last.usage,
        parent.conclusion.get("capacity_wait"),
        parent.spend,
        parent.limits,
        parent.disposition,
        parent.objective,
        parent.plan,
        [
            (a.id, a.status, a.decision, a.observation, a.source_version, a.memory_version)
            for a in history
        ],
    ]
    return Evidence(digest(json.dumps(payload, default=str, sort_keys=True)), history)


async def reply_evidence(
    u: Unit,
    run: Run,
    dispatch: Change,
    question: Interrupt,
    cfg: Settings,
    config: Config,
    *,
    successor: Change | None = None,
) -> Evidence:
    """Bind the first clarification after a completed recheck to its exact read receipts."""
    meta = dispatch.detail
    case = await required(u)
    version = meta["confirmed_version"]
    parent = await get_run(u, UUID(meta["prior"]))
    previous = await actions(u, parent)
    current = await actions(u, run)
    turn = next((a for a in current if a.id == question.action_id), None)
    if not turn:
        raise Failure(409, "stale_unsent_step")
    format_wait = parent.status == "CANCELLED"
    require(
        current
        and len(previous) >= 2
        and (
            (cfg.continuation_run == run.id and cfg.unsent_action is None)
            if successor is None
            else (
                successor.detail.get("prior") == str(run.id)
                and successor.detail.get("run") == str(cfg.continuation_run)
                and successor.detail.get("capability_receipt")
                and successor.cycle == dispatch.cycle
                and successor.actor_id == u.actor
                and successor.detail.get("campaign") == cfg.campaign
                and cfg.unsent_action
            )
        )
        and cfg.campaign
        and cfg.campaign == meta["campaign"] == config.options.campaign
        and config.provider == "groq_free"
        and config.options.guard_backend == "local"
        and dispatch.cycle == case.cycle
        and meta["stage"] == "reassessment"
        and meta["evidence_digest"]
        and run.actor_id == parent.actor_id == case.owner == u.actor
        and run.model == parent.model == PROFILE
        and run.capabilities == parent.capabilities
        and not {"product", "repair"}.intersection(run.capabilities)
        and str(previous[-1].id) == meta["unsent_action"]
        and previous[-1].source_version == version
        and previous[-1].memory_version == current[0].memory_version
        and question.run_id == run.id
        and question.actor_id == u.actor
        and question.category == "CLARIFICATION"
        and question.version == version
        and turn.source_version == version
        and turn.memory_version + 1 == question.memory_version
    )
    if format_wait:
        origin = await stamp(u, parent.id)
        if not origin:
            raise Failure(409, "stale_unsent_step")
        require(
            len(previous) == 2
            and expired(parent, previous[-1], cfg.campaign, retired=True)
            and previous[0].status == "REJECTED"
            and previous[0].decision is None
            and previous[0].observation.get("error") == "format_retry"
            and len(previous[0].usage.get("invocations", [])) == 1
            and previous[0].usage["invocations"][0]["status"] == 400
            and origin.cycle == case.cycle
            and origin.detail.get("campaign") == cfg.campaign
            and origin.detail.get("evidence_gap") == ANSWER_HISTORY
            and origin.detail.get("confirmed_version") == version
        )
        if question.status == "ANSWER":
            original_run = await get_run(u, UUID(origin.detail["prior"]))
            await answered_history(
                u,
                original_run,
                await actions(u, original_run),
                version,
                case.cycle,
                cfg.campaign,
                successor=question,
            )
    else:
        require(
            parent.status == "BUDGET_EXHAUSTED"
            and parent.conclusion.get("reason") == "request_too_large"
            and unsent_size_failure(previous[-1])
            and turn.id == current[0].id
        )
    try:
        await asyncio.to_thread(Ledger(config.options).require_unsent, parent.id, previous[-1].id)
    except Blocked as exc:
        raise Failure(409, exc.code) from None
    receipts = list(
        await u.db.scalars(
            scoped(u, Progress)
            .where(
                Progress.run_id == run.id,
                Progress.actor_id == u.actor,
                Progress.kind == "EVIDENCE_RECHECKED",
            )
            .order_by(Progress.sequence)
        )
    )
    original = [e.detail for e in receipts if e.detail["version"] == version]
    ids = [UUID(e["action"]) for e in original]
    require(bool(ids) != format_wait and len(ids) == len(set(ids)))
    history: list[Action] = []
    for receipt, aid in zip(original, ids, strict=True):
        a = await u.db.scalar(scoped(u, Action).where(Action.id == aid))
        if not a:
            raise Failure(409, "stale_unsent_step")
        d = Decision.model_validate(a.decision)
        require(
            str(a.run_id) == receipt["prior"]
            and isinstance(d.action, Call)
            and d.action.tool == receipt["name"]
            and d.action.tool in {"productivity", "archive", "issue", "repo_search"}
            and not a.observation.get("truncated")
        )
        history.append(a)
    if format_wait:
        history = current[: current.index(turn)]
        require(
            history
            and all(
                a.source_version == version
                and a.memory_version == turn.memory_version
                and (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
                and (a.decision or {})["action"]["tool"] in {"archive", "dashboard"}
                and not a.observation.get("truncated")
                for a in history
            )
        )
    else:
        require(
            [a.id for a in history if a.run_id == parent.id] == [a.id for a in previous[:-2]]
            and (previous[-2].decision or {}).get("action", {}).get("kind")
            in {"CLASSIFY", "ASK_USER"}
        )
        history.append(previous[-2])
    require(len(history) - int(not format_wait) <= run.limits["tools"] // 2)
    for i, step in enumerate([*history, turn]):
        require(step.actor_id == u.actor and step.status == "SUCCEEDED" and step.finished)
        decision = Decision.model_validate(step.decision)
        enforce(decision, step.usage["checks"])
        references(decision.evidence, history[:i])
    ask = Decision.model_validate(turn.decision).action
    require(
        isinstance(ask, Ask)
        and question.prompt == ask.question
        and question.key == ask.key
        and question.binding
        == digest(f"{turn.id}/{version}/{question.memory_version}/{ask.model_dump_json()}")
    )
    snapshot = [
        meta,
        question.id,
        question.binding,
        original,
        previous[-1].usage,
        [(a.id, a.decision, a.observation, a.usage) for a in history],
    ]
    return Evidence(digest(json.dumps(snapshot, default=str, sort_keys=True)), history)


def capability_hold(step: Action) -> bool:
    """Only a validated inventory escalation, never a denial or an ambiguous transmission."""
    calls = step.usage.get("invocations", [])
    checks = step.usage.get("checks", {})
    action = (step.decision or {}).get("action", {})
    return bool(
        step.status == "SUCCEEDED"
        and step.finished
        and not step.usage.get("error")
        and action.get("kind") == "ESCALATE"
        and action.get("destination") == "engineering"
        and action.get("next_step")
        and checks.get("phase") == "capability_observation"
        and checks.get("guard") == "passed"
        and checks.get("guard_backend") == "local"
        and checks.get("action_family") == "ESCALATE"
        and checks.get("sent") is True
        and checks.get("validation_phase") == "validated"
        and checks.get("independent_review_invoked") is False
        and checks.get("safety_allow") is None
        and len(calls) == 1
        and calls[0].get("status") == 200
        and calls[0].get("outcome") == "validated"
        and calls[0].get("task") == Task.SELECT
        and calls[0].get("resolution") == str(step.run_id)
        and calls[0].get("correlation") == str(step.id)
    )


async def capability_evidence(
    u: Unit,
    run: Run,
    dispatch: Change,
    cfg: Settings,
    config: Config,
    *,
    successor: Change | None = None,
) -> Evidence:
    """Reconcile a completed clarification and its inventory gap with the original receipts."""
    from .tools import inspect

    rows = await actions(u, run)
    version = (await fetch(u.db, u.access, u.issue)).version
    require(
        dispatch.detail.get("unsent_action")
        and not dispatch.detail.get("capability_receipt")
        and run.status == "ESCALATED"
        and run.conclusion.get("reason") == "ESCALATE"
        and not run.disposition
        and "engineering" in run.capabilities
        and len(rows) == 2
        and rows[1].actor_id == u.actor
        and capability_hold(rows[1])
        and rows[1].source_version == version
        and rows[1].memory_version == await u.version()
        and await confirmed_answer(u, run, rows[0], version)
    )
    question = (
        await u.db.scalars(
            scoped(u, Interrupt).where(
                Interrupt.run_id == run.id,
                Interrupt.action_id == rows[0].id,
                Interrupt.status == "ANSWER",
            )
        )
    ).one_or_none()
    if not question or not question.reply_id:
        raise Failure(409, "stale_continuation")
    proof = await reply_evidence(u, run, dispatch, question, cfg, config, successor=successor)
    answer = await u.db.scalar(u.scoped(Message).where(Message.id == question.reply_id))
    renewal = await u.db.scalar(
        scoped(u, Change).where(
            Change.kind == "RESUME_CONFIRMED",
            Change.actor_id == u.actor,
            Change.version == question.version,
            Change.cycle == dispatch.cycle,
            Change.detail["checkpoint"].as_string() == "clarification",
            Change.detail["run"].as_string() == str(run.id),
            Change.detail["interrupt"].as_string() == str(question.id),
            Change.detail["campaign"].as_string() == cfg.campaign,
            Change.detail["evidence_digest"].as_string() == proof.binding,
        )
    )
    if not renewal or not answer:
        raise Failure(409, "stale_continuation")
    finding = proof.history[-1].observation.get("data") or {}
    require(
        len(answer.content) <= 900
        and finding.get("certainty") == "PROVISIONAL"
        and finding.get("committed") is False
        and finding.get("missing")
        and all((a.decision or {})["action"].get("tool") != "repo_search" for a in proof.history)
    )
    reads = [str(a.id) for a in proof.history[:-1]]
    rechecked = list(
        await u.db.scalars(
            scoped(u, Progress)
            .where(
                Progress.run_id == run.id,
                Progress.actor_id == u.actor,
                Progress.kind == "EVIDENCE_RECHECKED",
                Progress.detail["version"].as_integer() == version,
            )
            .order_by(Progress.sequence)
        )
    )
    require(reads and reads == [e.detail["action"] for e in rechecked])
    scope = await bound(u, run, config.crm_organization)
    require("engineering" in scope.allowed())
    baseline = await asyncio.to_thread(inspect, u.issue, "repo_metadata", {})
    snapshot = [
        proof.binding,
        version,
        question.reply_id,
        answer.content,
        renewal.id,
        rows[1].id,
        rows[1].decision,
        rows[1].usage,
        baseline,
    ]
    return Evidence(digest(json.dumps(snapshot, sort_keys=True, default=str)), proof.history)


async def inventory_checkpoint(
    u: Unit,
    parent: Run,
    held: Run,
    origin: Change,
    rows: list[Action],
    version: int,
    cfg: Settings,
    config: Config,
) -> Evidence:
    """Resume only unsent synthesis after an authorized, completed snapshot search."""
    start = await stamp(u, held.id)
    if not start or len(rows) not in (2, 3):
        raise Failure(409, "stale_unsent_step")
    read, pending = rows[-2:]
    require(
        parent.status == "BUDGET_EXHAUSTED"
        and parent.conclusion.get("reason") == "request_too_large"
        and origin.detail["confirmed_version"] == version
        and parent.capabilities == held.capabilities
        and unsent_size_failure(pending)
        and pending.usage["checks"]["phase"] == "scoped_classification"
        and all(
            a.actor_id == u.actor
            and a.source_version == version
            and a.memory_version == pending.memory_version
            for a in rows
        )
        and read.status == "SUCCEEDED"
        and read.finished
        and read.usage.get("checks", {}).get("phase") == "capability_observation"
        and not read.observation.get("truncated")
        and not read.observation.get("data", {}).get("truncated")
    )
    if len(rows) == 3:
        rejected = rows[0]
        calls = rejected.usage.get("invocations", [])
        require(
            rejected.status == "REJECTED"
            and rejected.decision is None
            and rejected.observation.get("error") == "format_retry"
            and len(calls) == 1
            and calls[0].get("status") == 400
            and calls[0].get("task") == Task.SELECT
            and calls[0].get("correlation") == str(rejected.id)
            and calls[0].get("resolution") == str(parent.id)
            and rejected.usage["checks"].get("safety_allow") is None
            and rejected.usage["checks"].get("independent_review_invoked") is False
        )
    proof = await capability_evidence(u, held, start, cfg, config, successor=origin)
    require(proof.binding == origin.detail["capability_receipt"])
    decision = Decision.model_validate(read.decision)
    require(isinstance(decision.action, Call) and decision.action.tool == "repo_search")
    enforce(decision, read.usage["checks"])
    references(decision.evidence, proof.history)
    snapshot = [
        proof.binding,
        parent.id,
        parent.spend,
        parent.limits,
        [(a.id, a.status, a.decision, a.observation, a.usage) for a in rows],
    ]
    return Evidence(
        digest(json.dumps(snapshot, sort_keys=True, default=str)), [*proof.history, read]
    )


async def revalidate(
    u: Unit, run: Run, ctx: Scope, dispatch: Change, cfg: Settings, config: Config, *, first: bool
) -> list[Action]:
    meta = dispatch.detail
    version = meta["confirmed_version"]
    if cfg.continuation_run == run.id and not first:
        from resolveos.ops.generation import generation

        question = await u.db.scalar(
            scoped(u, Interrupt).where(
                Interrupt.run_id == run.id,
                Interrupt.version == version,
                Interrupt.category == "CLARIFICATION",
                Interrupt.status == "ANSWER",
            )
        )
        if not question:
            raise Failure(409, "stale_unsent_step")
        turn = await u.db.scalar(
            scoped(u, Action).where(Action.run_id == run.id, Action.id == question.action_id)
        )
        if not turn:
            raise Failure(409, "stale_unsent_step")
        proof = await reply_evidence(u, run, dispatch, question, cfg, config)
        version += 1
        require(
            (await fetch(u.db, u.access, u.issue)).version == version
            and await confirmed_answer(u, run, turn, version)
            and await u.db.scalar(
                scoped(u, Change).where(
                    Change.kind == "RESUME_CONFIRMED",
                    Change.actor_id == u.actor,
                    Change.version == question.version,
                    Change.cycle == dispatch.cycle,
                    Change.detail["checkpoint"].as_string() == "clarification",
                    Change.detail["run"].as_string() == str(run.id),
                    Change.detail["interrupt"].as_string() == str(question.id),
                    Change.detail["campaign"].as_string() == cfg.campaign,
                    Change.detail["generation"].as_string() == generation(config, cfg),
                    Change.detail["evidence_digest"].as_string() == proof.binding,
                )
            )
        )
        first = True
    else:
        parent = await get_run(u, UUID(meta["prior"]))
        proof = await checkpoint(u, parent, cfg, config, retired=True)
        require(
            proof.binding == meta["evidence_digest"]
            and str(cfg.unsent_action) == meta["unsent_action"]
            and meta["campaign"] == cfg.campaign
            and dispatch.cycle == (await required(u)).cycle
            and run.actor_id == u.actor
            and parent.capabilities == run.capabilities
        )
    return await refresh_history(u, run, ctx, proof, version, first)


async def refresh_history(
    u: Unit, run: Run, ctx: Scope, proof: Evidence, version: int, first: bool
) -> list[Action]:
    receipts = list(
        await u.db.scalars(
            select(Progress.detail)
            .where(
                Progress.organization_id == u.org,
                Progress.issue_id == u.issue,
                Progress.run_id == run.id,
                Progress.kind == "EVIDENCE_RECHECKED",
                Progress.detail["version"].as_integer() == version,
            )
            .order_by(Progress.sequence)
        )
    )
    calls = [
        a for a in proof.history if (a.decision or {}).get("action", {}).get("kind") == "CALL_TOOL"
    ]
    carried = [a for a in proof.history if a.run_id != run.id]
    if receipts or not first:
        require(
            [(e["prior"], e["action"]) for e in receipts]
            == [(str(a.run_id), str(a.id)) for a in calls]
        )
        return carried
    for a in calls:
        call = Decision.model_validate(a.decision).action
        if not isinstance(call, Call):
            raise Failure(409, "stale_unsent_step")
        tool, args = ctx.authorize(call)
        require(tool.idempotent and run.spend["tools"] < run.limits["tools"])
        run.spend = run.spend | {"tools": run.spend["tools"] + 1}
        await event(
            u, run, "RECHECK_AUTHORIZED", prior=str(a.run_id), action=str(a.id), name=tool.name
        )
        result = await tool.execute(ctx, args)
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
            prior=str(a.run_id),
            action=str(a.id),
            version=version,
            name=tool.name,
        )
    return carried
