"""Validate operator-bound specialist continuations without mutating terminal runs."""

import json
import sqlite3
from uuid import UUID

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.engineering.index import Inspect, inspect
from resolveos.engineering.registry import approved, investigation
from resolveos.flow.models import Change
from resolveos.memory.store import Unit
from resolveos.persistence.models import Issue

from .contracts import Call, Decision
from .gates import reconcile, tool
from .models import Action, Run
from .orchestration import enforce
from .routing import PROFILE, RepairLink
from .service import actions, bound, get_run
from .source_evidence import SourceRefs, linked_sources, validate_source


async def handoff_sources(u: Unit, origin: Run) -> list[Action]:
    """Keep prior observation IDs outside the new journal and recheck the definition."""
    if (
        origin.model != PROFILE
        or origin.status != "HANDOFF_REQUIRED"
        or origin.disposition.get("label") != "BUG"
        or not origin.disposition.get("committed")
        or origin.conclusion.get("destination") != "engineering"
    ):
        raise Failure(409, "stale_handoff")
    ids = [UUID(k) for k in origin.disposition["evidence"]]
    history = await actions(u, origin)
    claims = []
    for entry in history:
        if entry.status != "SUCCEEDED" or not entry.finished or not entry.decision:
            continue
        decision = Decision.model_validate(entry.decision)
        if decision.action.kind in ("CLASSIFY", "HANDOFF"):
            enforce(decision, entry.usage.get("checks", {}))
            if not set(ids).issubset(decision.evidence):
                raise Failure(409, "stale_handoff")
            claims.append(decision.action.kind)
    if not ids or claims != ["CLASSIFY", "HANDOFF"]:
        raise Failure(409, "stale_handoff")
    rows = list(
        await u.db.scalars(
            select(Action).where(
                Action.id.in_(ids),
                Action.organization_id == u.org,
                Action.issue_id == u.issue,
                Action.actor_id == u.actor,
                Action.status == "SUCCEEDED",
                Action.finished.is_not(None),
            )
        )
    )
    if len(rows) != len(ids):
        raise Failure(409, "stale_handoff")
    for row in rows:
        if row.observation.get("truncated") or not row.decision:
            raise Failure(409, "stale_handoff")
        enforce(Decision.model_validate(row.decision), row.usage.get("checks", {}))
    context = await bound(u, origin, u.org)
    current = await reconcile(context, {tool(a): a.observation["data"] for a in rows})
    if json.loads(json.dumps(current)) != origin.disposition.get("comparison"):
        raise Failure(409, "changed_evidence")
    return rows


def source_stall(rows: list[Action]) -> bool:
    """Two failed lookups followed by a refused duplicate, before any edit."""
    if len(rows) < 3 or not all(
        tool(row) == "inspect_symbol" and row.finished for row in rows[-3:]
    ):
        return False
    try:
        # Rejected duplicates are rolled back before a fingerprint is persisted.
        lookups = [
            Inspect.model_validate_json((row.decision or {})["action"]["arguments"])
            for row in rows[-3:]
        ]
    except (KeyError, TypeError, ValueError):
        return False
    return (
        lookups[-1] in lookups[:-1]
        and all(
            row.status == "FAILED" and row.observation.get("error") == "invalid_source_or_edit"
            for row in rows[-3:-1]
        )
        and rows[-1].status == "REJECTED"
        and rows[-1].observation.get("error") == "not_retryable"
    )


def unsent_analysis(rows: list[Action]) -> bool:
    if len(rows) < 2:
        return False
    source, failure = rows[-2:]
    checks = failure.usage.get("checks", {})
    return (
        tool(source) == "inspect_symbol"
        and source.status == "SUCCEEDED"
        and source.finished is not None
        and source.source_version == failure.source_version
        and source.memory_version == failure.memory_version
        and not source.observation.get("truncated")
        and failure.status == "FAILED"
        and failure.finished is not None
        and failure.decision is None
        and failure.usage.get("error") == "request_too_large"
        and checks.get("phase") == "engineering_analysis"
        and checks.get("guard") == "passed"
        and checks.get("provider_dispatched") is False
        and checks.get("attempted") == 0
        and not checks.get("receipts")
        and not failure.usage.get("invocations")
    )


async def prior_inspection(u: Unit, rid: UUID) -> dict[str, str | int]:
    """Recheck navigation against the approved export. Never import foreign citations."""
    run = await get_run(u, rid)
    rows = await actions(u, run)
    if (
        run.actor_id != u.actor
        or run.status != "BUDGET_EXHAUSTED"
        or run.conclusion.get("reason") != "request_too_large"
        or not unsent_analysis(rows)
    ):
        raise Failure(409, "stale_handoff")
    source = rows[-2]
    d = Decision.model_validate(source.decision)
    enforce(d, source.usage.get("checks", {}))
    if not isinstance(d.action, Call):
        raise Failure(409, "stale_handoff")
    files = approved(u, (await investigation(u, rid)).baseline)
    try:
        target = Inspect.model_validate_json(d.action.arguments)
        current = inspect(files, target)
    except ValueError:
        raise Failure(409, "changed_evidence") from None
    if json.loads(json.dumps(current)) != source.observation.get("data"):
        raise Failure(409, "changed_evidence")
    return {"symbol": target.symbol, "line": target.line}


async def continuation(
    u: Unit,
    issue: Issue,
    last: Run,
    start: Change,
    terminal: Change | None,
    link: RepairLink,
    profile: str | None,
) -> tuple[UUID, SourceRefs]:
    from .intake import stamp

    if link.allocation_run:
        # Only an owner-confirmed, read-only discovery exhaustion can proceed.
        # Keep the old grant and each side effect in their original journals.
        rows = await actions(u, last)
        original = await investigation(u, last.id)
        if (
            last.id != link.allocation_run
            or link.issue != u.issue
            or link.organization != u.org
            or last.status != "BUDGET_EXHAUSTED"
            or last.conclusion.get("reason") != "campaign_allocation"
            or last.actor_id != u.actor
            or last.model != PROFILE
            or "repair" not in last.capabilities
            or last.spend.get("attempts") != 0
            or last.spend.get("executions") != 0
            or issue.classification != "BUG"
            or start.detail.get("retry_of") != str(link.source_run)
            or start.detail.get("stage") != "engineering"
            or start.detail.get("campaign") != f"linked_repair_{link.interrupted.hex}"
            or not profile
            or start.detail.get("profile") != profile
            or original.objective["profile"] != profile
            or not terminal
            or terminal.cycle != start.cycle
            or terminal.version != issue.version
            or start.detail.get("confirmed_version") != issue.version
            or not rows
            or rows[-1].status != "FAILED"
            or rows[-1].decision is not None
            or rows[-1].memory_version != await u.version()
            or rows[-1].source_version != issue.version
            or any(
                tool(a) != "inspect_symbol" or a.status not in {"SUCCEEDED", "REJECTED"}
                for a in rows[:-1]
            )
        ):
            raise Failure(409, "stale_handoff")
        origin = await get_run(u, UUID(start.detail["prior"]))
        accepted = await stamp(u, origin.id)
        if (
            not accepted
            or accepted.cycle != start.cycle
            or accepted.detail.get("stage") not in {"investigation", "recovery"}
        ):
            raise Failure(409, "stale_handoff")
        await handoff_sources(u, origin)
        sources = await linked_sources(u, last, original.baseline)
        files = approved(u, original.baseline)
        if not sources:
            raise Failure(409, "changed_evidence")
        return origin.id, tuple(validate_source(a, files, issue.version) for a in sources)

    followup = link.source_failure is not None
    checkpoint = link.source_checkpoint is not None
    expected_prior = (
        link.source_checkpoint
        if link.source_run
        else link.source_failure
        if checkpoint
        else link.interrupted
        if followup
        else None
    )
    source_refs: SourceRefs = ()
    reason = (
        "request_too_large" if checkpoint else "no_progress" if followup else "invalid_evidence"
    )
    previous = f"linked_repair_{link.interrupted.hex}" if followup else link.previous_campaign
    if (
        link.organization != u.org
        or link.issue != u.issue
        or link.predecessor != last.id
        or not profile
        or profile != start.detail.get("profile")
        or start.detail.get("stage") != "engineering"
        or start.detail.get("retry_of") != (str(expected_prior) if expected_prior else None)
        or start.detail.get("campaign") != previous
        or not start.detail.get("prior")
        or "repair" not in last.capabilities
        or issue.classification != "BUG"
        or last.status != ("BUDGET_EXHAUSTED" if checkpoint else "ESCALATED")
        or last.conclusion.get("reason") != reason
        or last.spend.get("attempts") != 0
        or last.spend.get("executions") != 0
        or not terminal
        or terminal.version != issue.version
        or terminal.cycle != start.cycle
    ):
        raise Failure(409, "review_outcome")
    rows = await actions(u, last)
    if (
        not rows
        or (followup and not checkpoint and not source_stall(rows))
        or (checkpoint and not unsent_analysis(rows))
        or (
            not followup
            and (
                rows[-1].status != "FAILED"
                or rows[-1].decision is not None
                or rows[-1].usage.get("error") != "invalid_evidence"
                or rows[-1].usage.get("checks", {}).get("validation_phase") != "evidence"
            )
        )
        or rows[-1].source_version != issue.version
        or rows[-1].memory_version != await u.version()
    ):
        raise Failure(409, "stale_handoff")
    origin = await get_run(u, UUID(start.detail["prior"]))
    accepted = await stamp(u, origin.id)
    if (
        not accepted
        or accepted.cycle != start.cycle
        or accepted.detail.get("stage") not in {"investigation", "recovery"}
    ):
        raise Failure(409, "stale_handoff")
    if followup:
        first = await stamp(u, link.interrupted)
        predecessor = await get_run(u, link.interrupted)
        if (
            not first
            or first.cycle != start.cycle
            or first.detail.get("stage") != "engineering"
            or first.detail.get("retry_of")
            or first.detail.get("campaign") != link.previous_campaign
            or first.detail.get("prior") != str(origin.id)
            or first.detail.get("profile") != profile
            or predecessor.actor_id != u.actor
            or predecessor.status != "ESCALATED"
            or predecessor.conclusion.get("reason") != "invalid_evidence"
            or predecessor.spend.get("attempts") != 0
            or predecessor.spend.get("executions") != 0
        ):
            raise Failure(409, "stale_handoff")
    if checkpoint:
        from .gateway import Config
        from .quota import Blocked, Ledger

        if not link.source_failure:
            raise Failure(409, "stale_handoff")
        stalled = await get_run(u, link.source_failure)
        middle = await stamp(u, stalled.id)
        options = Config().options
        if (
            options.repair_link != link
            or not middle
            or middle.cycle != start.cycle
            or middle.detail.get("retry_of") != str(link.interrupted)
            or middle.detail.get("stage") != "engineering"
            or middle.detail.get("prior") != str(origin.id)
            or middle.detail.get("profile") != profile
            or middle.detail.get("campaign") != previous
            or stalled.actor_id != u.actor
            or stalled.status != "ESCALATED"
            or stalled.conclusion.get("reason") != "no_progress"
            or stalled.spend.get("attempts") != 0
            or stalled.spend.get("executions") != 0
            or not source_stall(await actions(u, stalled))
        ):
            raise Failure(409, "stale_handoff")
        try:
            ledger = Ledger(options)
            ledger.require_unsent(last.id, rows[-1].id)
            if link.source_run and link.source_checkpoint:
                prior = await get_run(u, link.source_checkpoint)
                checkpoint_start = await stamp(u, prior.id)
                prior_rows = await actions(u, prior)
                if (
                    not checkpoint_start
                    or checkpoint_start.cycle != start.cycle
                    or checkpoint_start.detail.get("stage") != "engineering"
                    or checkpoint_start.detail.get("retry_of") != str(link.source_failure)
                    or checkpoint_start.detail.get("prior") != str(origin.id)
                    or checkpoint_start.detail.get("profile") != profile
                    or checkpoint_start.detail.get("campaign") != previous
                    or prior.model != PROFILE
                    or prior.status != "BUDGET_EXHAUSTED"
                    or prior.conclusion.get("reason") != "request_too_large"
                    or prior.spend.get("attempts") != 0
                    or prior.spend.get("executions") != 0
                    or not unsent_analysis(prior_rows)
                    or prior_rows[-1].memory_version != await u.version()
                ):
                    raise Failure(409, "stale_handoff")
                ledger.require_unsent(prior.id, prior_rows[-1].id)
                files = approved(u, (await investigation(u, prior.id)).baseline)
                source_refs = tuple(
                    validate_source(row, files, issue.version)
                    for row in prior_rows + rows
                    if row.status == "SUCCEEDED" and tool(row) == "inspect_symbol"
                )
        except Blocked as exc:
            raise Failure(429, exc.code) from None
        except (sqlite3.Error, OSError):
            raise Failure(503, "accounting_unavailable") from None
        if not link.source_run:
            await prior_inspection(u, last.id)
    original = await investigation(u, last.id)
    approved(u, original.baseline)
    if original.objective["profile"] != profile:
        raise Failure(409, "stale_baseline")
    await handoff_sources(u, origin)
    return origin.id, source_refs
