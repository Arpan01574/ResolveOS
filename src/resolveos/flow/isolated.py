"""Trusted, one-shot deployment to the short-lived CollectCRM Docker harness only."""

import asyncio
from uuid import UUID, uuid5

from pydantic import ValidationError

from resolveos.agent.intake import stamp
from resolveos.agent.models import Action, Payload, Run
from resolveos.agent.routing import PRIMARY, PROFILE, Task
from resolveos.core.errors import Failure
from resolveos.engineering.models import Attempt, Investigation, Verification
from resolveos.engineering.verification import Job, receipt
from resolveos.memory.store import Store, Unit
from resolveos.persistence.issues import fetch
from resolveos.product.repository import get
from resolveos.sandbox.controller import run
from resolveos.sandbox.outcome import ReportScope

from .contracts import Attest, Receipt
from .core import record, required, responsible
from .models import Target
from .validation import deliver, delivery, head, valid_target


async def authorize(u: Unit, candidate: str) -> tuple[Target, Investigation, Attempt, Verification]:
    c = await required(u)
    await responsible(u, c)
    target = await head(u, c)
    if (
        not target
        or target.kind != "REPAIR"
        or not target.verification_id
        or (await fetch(u.db, u.access, u.issue)).status != "PROPOSED_RESOLUTION"
        or target.definition["artifact"] != candidate
        or await delivery(u, target)
    ):
        raise Failure(409, "approved_target_required")
    # Re-open the protected receipts and check the reviewer's current authority.
    await valid_target(u, c, target)
    proof = await get(u, Verification, target.verification_id)
    investigation = await get(u, Investigation, proof.investigation_id)
    actor = await get(u, Run, investigation.run_id)
    if (
        actor.model != PROFILE
        or not proof.attempt_id
        or investigation.profile not in {"collection_dashboard", "date_boundary"}
    ):
        raise Failure(403, "live_repair_required")
    attempt = await get(u, Attempt, proof.attempt_id)
    action = await get(u, Action, attempt.id)
    if (
        action.run_id != actor.id
        or action.status != "SUCCEEDED"
        or not any(
            event["task"] == Task.REPAIR
            and event["model"] == PRIMARY
            and event["outcome"] == "validated"
            for event in action.usage.get("invocations", [])
        )
    ):
        raise Failure(403, "authorship_required")
    return target, investigation, attempt, proof


async def original_scope(u: Unit, i: Investigation) -> tuple[ReportScope, list[int]]:
    dispatch = await stamp(u, i.run_id)
    if (
        not dispatch
        or dispatch.detail.get("stage") != "engineering"
        or not dispatch.detail.get("prior")
    ):
        raise Failure(409, "original_scope_required")
    origin = await get(u, Run, UUID(dispatch.detail["prior"]))
    facts = origin.disposition
    comparison = facts.get("comparison", {})
    expected = comparison.get("expected")
    if (
        origin.status != "HANDOFF_REQUIRED"
        or facts.get("label") != "BUG"
        or not facts.get("committed")
        or not facts.get("evidence")
        or not comparison.get("definition")
        or not isinstance(expected, list)
        or len(expected) != 2
        or any(type(v) is not int or v < 0 for v in expected)
    ):
        raise Failure(409, "original_scope_required")
    try:
        return ReportScope.model_validate(comparison.get("scope")), expected
    except ValidationError:
        raise Failure(409, "original_scope_required") from None


async def launch(store: Store, candidate: str) -> Payload:
    async with store.transaction("isolated_prepare") as u:
        t, i, a, v = await authorize(u, candidate)
        operation = uuid5(t.id, "isolated/" + candidate)
        job = Job(
            operation=operation,
            workspace=a.workspace,
            candidate=candidate,
            attempt=a.id,
            profile=i.profile,
            timeout=90,
        )
        target_id = t.id
        scope, expected = await original_scope(u, i)
    # No open issue transaction across Docker execution. The controller rejects replay.
    result = await asyncio.to_thread(
        run,
        job.workspace,
        job.profile,
        job.timeout,
        operation=operation,
        expected=candidate,
        delivery=scope,
    )
    async with store.transaction("isolated_receipt", write=True) as u:
        t, i, a, v = await authorize(u, candidate)
        if target_id != t.id or await original_scope(u, i) != (scope, expected):
            raise Failure(409, "stale_target")
        actual, details = receipt(i, job, a)
        prior = v.report["controller"]
        if (
            actual != result
            or not actual.business
            or actual.business.scope != scope
            or actual.status != "PASSED"
            or actual.cleanup != "clean"
            or not actual.images
            or actual.images != prior["images"]
            or actual.checks != prior["checks"]
        ):
            raise Failure(409, "isolated_check_failed")
        c = await required(u)
        environment = "ros-" + operation.hex
        await record(
            u,
            c,
            "ISOLATED_EXECUTION",
            "Temporary CollectCRM deployment and protected HTTP checks",
            verification=str(v.id),
            target=str(t.id),
            artifact=candidate,
            environment=environment,
            operation=str(operation),
            started=actual.started_at.isoformat(),
            checks=actual.checks,
            original_observation=actual.business.model_dump(mode="json"),
            expected=expected,
            matched=[actual.business.amount_minor, actual.business.count] == expected,
            images=actual.images,
            artifacts=details["artifacts"],
            cleanup=actual.cleanup,
        )
        reason = f"Temporary isolated execution {operation}. Review acceptance against the original request."
        attested = await deliver(
            u,
            c,
            Attest(
                action="attest",
                target=t.id,
                environment=environment,
                artifact=candidate,
                purpose="delivery",
                reason=reason,
            ),
        )
        delivery_record = await deliver(
            u,
            c,
            Receipt(
                action="deliver",
                target=t.id,
                environment=environment,
                artifact=candidate,
                evidence=attested["evidence"],
                reason=reason,
            ),
            isolated=True,
        )
        return dict(
            delivery=delivery_record["delivery"],
            execution=operation,
            candidate=candidate,
            environment=environment,
            checks=actual.checks,
            cleanup=actual.cleanup,
            status="DELIVERED",
            validation="Pending independent business validation",
        )
