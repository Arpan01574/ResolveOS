"""Trusted, one-shot deployment to the short-lived CollectCRM Docker harness only."""

import asyncio
from uuid import uuid5

from resolveos.agent.models import Action, Payload, Run
from resolveos.agent.routing import PRIMARY, PROFILE, Task
from resolveos.core.errors import Failure
from resolveos.engineering.models import Attempt, Investigation, Verification
from resolveos.engineering.verification import Job, receipt
from resolveos.memory.store import Store, Unit
from resolveos.persistence.issues import fetch
from resolveos.product.repository import get
from resolveos.sandbox.controller import run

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
    # No open issue transaction across Docker execution. The controller rejects replay.
    result = await asyncio.to_thread(
        run, job.workspace, job.profile, job.timeout, operation=operation, expected=candidate
    )
    async with store.transaction("isolated_receipt", write=True) as u:
        t, i, a, v = await authorize(u, candidate)
        if target_id != t.id:
            raise Failure(409, "stale_target")
        actual, details = receipt(i, job, a)
        prior = v.report["controller"]
        if (
            actual != result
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
