"""Recheck original live reads on an explicitly owner-bound recovery. Never copy a verdict."""

import json
from time import perf_counter
from uuid import UUID

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.flow.contracts import Settings
from resolveos.flow.core import required
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch

from .contracts import Call, Decision
from .gates import references
from .gateway import Config
from .intake import permitted, stamp
from .models import Action, Progress, Run
from .orchestration import enforce
from .routing import PROFILE, SECONDARY
from .service import actions, event, get_run
from .tools import Scope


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
    if not dispatched or dispatched.detail.get("stage") != "recovery":
        return []
    if not config.options.recovery_stop:
        raise Failure(409, "repair_budget")
    cfg = Settings()
    permitted(config, cfg, u.org, u.issue)
    prior = await get_run(u, UUID(dispatched.detail["prior"]))
    original = await stamp(u, prior.id)
    case = await required(u)
    issue = await fetch(u.db, u.access, u.issue)
    checks = dispatched.detail
    if (
        not original
        or original.cycle != case.cycle
        or dispatched.cycle != case.cycle
        or original.detail.get("stage") != "investigation"
        or not original.detail.get("campaign")
        or original.detail["campaign"] != cfg.campaign
        or checks["campaign"] != cfg.campaign
        or issue.version != checks["confirmed_version"]
        or case.owner != u.actor
        or cfg.recovery_run != prior.id
        or prior.model != PROFILE
        or prior.status != "ESCALATED"
        or prior.conclusion.get("reason") != "json_validate_failed"
        or prior.disposition.get("committed")
    ):
        raise Failure(409, "stale_recovery")
    original_rows = await actions(u, prior)
    if not original_rows or not any(
        item.get("model") == SECONDARY
        and item.get("task") == "verification"
        and item.get("outcome") == "json_validate_failed"
        for item in original_rows[-1].usage.get("invocations", [])
    ):
        raise Failure(409, "missing_verifier_receipt")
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
    rows: list[Action] = []
    for a in original_rows:
        if not a.decision or a.status != "SUCCEEDED" or not a.finished:
            continue
        d = Decision.model_validate(a.decision)
        call = d.action
        if not isinstance(call, Call):
            continue
        if call.tool not in {
            "dashboard",
            "breakdown",
            "audit",
            "policies",
            "eligibility",
            "productivity",
        }:
            raise Failure(409, "unsupported_recheck")
        tool, args = ctx.authorize(call)
        if (
            a.source_version != issue.version
            or not tool.idempotent
            or tool.operation != "crm"
            or a.observation.get("truncated")
        ):
            raise Failure(409, "stale_recovery")
        # The user approved replay of these exact reads. Revalidate the original
        # decision digest, dependency chain, screening and safety before each lookup.
        enforce(d, a.usage.get("checks", {}))
        references(d.evidence, rows)
        rows.append(a)
        if not receipts and first:
            if run.spend["tools"] >= run.limits["tools"]:
                raise Failure(429, "tool_limit")
            run.spend = run.spend | {"tools": run.spend["tools"] + 1}
            await event(
                u, run, "RECHECK_AUTHORIZED", prior=str(prior.id), action=str(a.id), name=tool.name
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
                prior=str(prior.id),
                action=str(a.id),
                name=tool.name,
                previous_request_id=before.get("request_id"),
                current_request_id=result.data.get("request_id"),
                duration_ms=round(1000 * (perf_counter() - started), 2),
            )
    if not rows or (
        (receipts or not first)
        and [(e["prior"], e["action"]) for e in receipts]
        != [(str(prior.id), str(a.id)) for a in rows]
    ):
        raise Failure(409, "incomplete_recovery")
    return rows
