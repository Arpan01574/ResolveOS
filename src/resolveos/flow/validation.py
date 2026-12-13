"""Separate work completion, human delivery evidence, acceptance and requester confirmation."""

from datetime import date
from uuid import UUID

from sqlalchemy import select

from resolveos.agent.contracts import ACTIVE
from resolveos.agent.models import Interrupt, Payload, Run
from resolveos.core.errors import Failure
from resolveos.engineering.models import Investigation, Publication, Verification
from resolveos.engineering.review import evidence
from resolveos.memory.models import Conflict
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Issue, Message
from resolveos.product.contracts import fingerprint
from resolveos.product.repository import active_role, get, latest, scoped
from resolveos.product.tickets import batch

from .contracts import Attest, Check, Feedback, Goal, InspectDelivery, Receipt, Verify
from .core import STAFF, block, open_blocks, record, resolve, responsible
from .models import Case, Change, Delivery, Job, Relation, Response, Target, Validation, Work
from .queue import clock
from .tracking import current_plan


async def head(u: Unit, c: Case) -> Target | None:
    t: Target | None = await u.db.scalar(
        scoped(u, Target).where(Target.cycle == c.cycle).order_by(Target.number.desc()).limit(1)
    )
    return t


async def delivery(u: Unit, t: Target) -> Delivery | None:
    d: Delivery | None = await u.db.scalar(scoped(u, Delivery).where(Delivery.target_id == t.id))
    return d


async def outcome(u: Unit, d: Delivery) -> Validation | None:
    v: Validation | None = await u.db.scalar(
        scoped(u, Validation).where(Validation.delivery_id == d.id)
    )
    return v


async def duplicate(u: Unit) -> Issue | None:
    link = await u.db.scalar(scoped(u, Relation).where(Relation.kind == "DUPLICATE"))
    if not link:
        raise Failure(409, "canonical_required")
    item: Issue | None = await u.db.scalar(
        select(Issue).where(Issue.organization_id == u.org, Issue.id == link.related)
    )
    return item


async def repair(u: Unit, ref: UUID | None) -> str:
    if not ref:
        raise Failure(409, "verification_required")
    v = await get(u, Verification, ref)
    i = await get(u, Investigation, v.investigation_id)
    run = await get(u, Run, i.run_id)
    a, proof, _ = await evidence(u, run, i)
    review = await u.db.scalar(
        scoped(u, Publication).where(
            Publication.verification_id == v.id, Publication.attempt_id == a.id
        )
    )
    if not review or proof.id != ref:
        raise Failure(409, "repair_review_required")
    vote = await get(u, Interrupt, review.interrupt_id)
    reviewer = review.outcome.get("reviewer")
    if (
        vote.status != "APPROVE"
        or vote.binding != review.binding
        or not reviewer
        or await active_role(u, UUID(reviewer)) not in STAFF
    ):
        raise Failure(409, "repair_review_required")
    return a.candidate


async def target(u: Unit, c: Case, x: Goal) -> Target:
    await responsible(u, c)
    issue = await fetch(u.db, u.access, u.issue)
    report = await u.db.scalar(u.scoped(Message).where(Message.sequence_number == 1))
    if not report:
        raise Failure(409, "original_missing")
    row = await latest(u)
    tickets = await batch(u)
    if (
        tickets or row or issue.classification in {"NEW_FEATURE", "ENHANCEMENT"}
    ) and x.kind != "PRODUCT":
        raise Failure(409, "product_target_required")
    if (
        issue.classification == "BUG" or await u.db.scalar(scoped(u, Investigation).limit(1))
    ) and x.kind != "REPAIR":
        raise Failure(409, "repair_target_required")
    canonical = await u.db.scalar(scoped(u, Relation).where(Relation.kind == "DUPLICATE"))
    if (canonical or issue.classification == "DUPLICATE") and x.kind != "DUPLICATE":
        raise Failure(409, "canonical_required")
    criteria: Payload = {"expected": x.expected}
    closure = None
    metrics = {}
    artifact = None
    if x.kind == "PRODUCT":
        if not tickets or not row or not await current_plan(u, tickets[0]):
            raise Failure(409, "approved_plan_required")
        sections = row.document["sections"]
        criteria = {
            f"{req}.{k}": ac
            for req, r in sections["requirements"].items()
            if r["priority"] == "must"
            for k, ac in r["criteria"].items()
        }
        if not criteria:
            raise Failure(409, "criteria_required")
        metrics = sections.get("metrics", {})
    elif x.kind == "REPAIR":
        artifact = await repair(u, x.verification)
        criteria["regressions"] = (
            "Confirm required protected regression controls on delivered revision"
        )
    elif x.kind == "DUPLICATE":
        base = await duplicate(u)
        if not base or base.status != "CLOSED":
            raise Failure(409, "canonical_unresolved")
        closure = await canonical_closure(u, base)
    last = await u.db.scalar(scoped(u, Target).order_by(Target.number.desc()).limit(1))
    data = x.model_dump(mode="json") | dict(
        criteria=criteria,
        metrics=metrics,
        artifact=artifact,
        original=str(report.id),
        classification=issue.classification,
        canonical_closure=closure,
    )
    item = await u.insert(
        Target(
            **u.keys,
            report=report.id,
            cycle=c.cycle,
            number=last.number + 1 if last else 1,
            version=issue.version,
            kind=x.kind,
            definition=data,
            revision_id=row.id if row else None,
            plan_id=tickets[0].plan_id if tickets else None,
            verification_id=x.verification if x.kind == "REPAIR" else None,
        )
    )
    for b in await open_blocks(u):
        if b.category in {"VALIDATION", "VALIDATION_FAILED", "MEASUREMENT"}:
            await resolve(u, c, b, "New validation target")
    await record(
        u,
        c,
        "TARGET",
        x.reason,
        status="IN_PROGRESS" if tickets else "PROPOSED_RESOLUTION",
        target=str(item.id),
    )
    return item


async def canonical_closure(u: Unit, base: Issue) -> str:
    value = await u.db.scalar(
        select(Change.id)
        .where(
            Change.issue_id == base.id, Change.organization_id == u.org, Change.kind == "CLOSURE"
        )
        .order_by(Change.sequence.desc())
        .limit(1)
    )
    if not value:
        raise Failure(409, "canonical_unresolved")
    return str(value)


async def valid_target(u: Unit, c: Case, t: Target) -> None:
    issue = await fetch(u.db, u.access, u.issue)
    if (
        issue.classification != t.definition["classification"]
        or t.version != issue.version
        or t.cycle != c.cycle
        or await head(u, c) != t
    ):
        raise Failure(409, "stale_target")
    row = await latest(u)
    if t.kind != "DUPLICATE" and await u.db.scalar(
        scoped(u, Relation).where(Relation.kind == "DUPLICATE")
    ):
        raise Failure(409, "stale_scope")
    if t.kind != "REPAIR" and await u.db.scalar(scoped(u, Investigation).limit(1)):
        raise Failure(409, "repair_target_required")
    if (row.id if row else None) != t.revision_id:
        raise Failure(409, "stale_scope")
    if t.kind == "PRODUCT":
        tickets = await batch(u)
        if not tickets or t.plan_id != tickets[0].plan_id or not await current_plan(u, tickets[0]):
            raise Failure(409, "obsolete_plan")
        done = set(
            await u.db.scalars(
                scoped(u, Work).where(Work.state == "DONE").with_only_columns(Work.ticket_id)
            )
        )
        if not {i.id for i in tickets} <= done:
            raise Failure(409, "unfinished_tickets")
    if t.kind == "DUPLICATE":
        base = await duplicate(u)
        if (
            not base
            or base.status != "CLOSED"
            or t.definition["canonical_closure"] != await canonical_closure(u, base)
        ):
            raise Failure(409, "canonical_unresolved")
    if (
        t.kind == "REPAIR"
        and u.access.role in STAFF
        and await repair(u, t.verification_id) != t.definition["artifact"]
    ):
        raise Failure(409, "stale_candidate")


async def proof(
    u: Unit, t: Target, ref: UUID, environment: str, artifact: str, purpose: str
) -> Change:
    item = await get(u, Change, ref)
    if (
        item.kind != "ATTESTATION"
        or item.cycle != t.cycle
        or item.detail
        != dict(target=str(t.id), environment=environment, artifact=artifact, purpose=purpose)
        or await active_role(u, item.actor_id) not in STAFF
    ):
        raise Failure(409, "invalid_evidence")
    if (
        t.kind == "PRODUCT"
        and purpose == "delivery"
        and await u.db.scalar(
            scoped(u, Change)
            .where(Change.sequence > item.sequence, Change.kind == "TICKET_UPDATED")
            .limit(1)
        )
    ):
        raise Failure(409, "work_changed")
    return item


async def deliver(u: Unit, c: Case, x: Receipt | Attest, *, isolated: bool = False) -> Payload:
    await responsible(u, c)
    t = await get(u, Target, x.target)
    await valid_target(u, c, t)
    if t.definition["artifact"] and t.definition["artifact"] != x.artifact:
        raise Failure(409, "candidate_mismatch")
    d = await delivery(u, t)
    if isinstance(x, Attest):
        if x.purpose != "delivery" and (
            not d or d.environment != x.environment or d.artifact != x.artifact
        ):
            raise Failure(409, "delivery_required")
        e = await record(
            u,
            c,
            "ATTESTATION",
            x.reason,
            target=str(t.id),
            environment=x.environment,
            artifact=x.artifact,
            purpose=x.purpose,
        )
        return dict(evidence=e.id)
    if d:
        raise Failure(409, "delivery_exists")
    await proof(u, t, x.evidence, x.environment, x.artifact, "delivery")
    binding = fingerprint(
        [str(u.org), str(u.issue), str(t.id), t.definition, x.model_dump(mode="json")]
    )
    d = await u.insert(
        Delivery(
            **u.keys,
            target_id=t.id,
            environment=x.environment,
            artifact=x.artifact,
            proof=x.evidence,
            binding=binding,
        )
    )
    for b in await open_blocks(u):
        if b.category == "DELIVERY":
            await resolve(u, c, b, "Delivery recorded")
    await record(
        u,
        c,
        "DELIVERY",
        x.reason,
        status="DELIVERED",
        delivery=str(d.id),
        binding=binding,
        source="isolated Docker receipt" if isolated else "human reported",
    )
    if t.definition["metrics"]:
        await block(u, c, "MEASUREMENT", "measurement", "Measure the agreed outcome.", c.owner)
    return dict(delivery=d.id, binding=binding)


async def measured(u: Unit, t: Target, d: Delivery) -> Payload | None:
    if not d.environment.startswith("ros-"):
        return None
    row = await u.db.scalar(
        scoped(u, Change)
        .where(
            Change.kind == "ISOLATED_EXECUTION",
            Change.cycle == t.cycle,
            Change.detail["artifact"].as_string() == d.artifact,
            Change.detail["target"].as_string() == str(t.id),
            Change.detail["environment"].as_string() == d.environment,
        )
        .order_by(Change.sequence.desc())
        .limit(1)
    )
    if not row:
        return None
    return {
        k: row.detail.get(k)
        for k in ("original_observation", "expected", "matched", "cleanup", "operation", "checks")
    }


async def inspect_delivery(u: Unit, c: Case, x: InspectDelivery) -> Payload:
    """Bind a staff decision and both attestations to one isolated execution atomically."""
    await responsible(u, c)
    t = await head(u, c)
    d = await delivery(u, t) if t else None
    if not t or t.kind != "REPAIR" or not d or d.binding != x.binding:
        raise Failure(409, "stale_delivery")
    observation = await measured(u, t, d)
    if not observation or not observation["operation"] or not observation["checks"]:
        raise Failure(409, "delivery_proof_missing")
    checks = {}
    passed = all(v is True for v in observation["checks"].values())
    if not passed and x.outcome == "PASSED":
        raise Failure(409, "regression_failure")
    for purpose in ("expected", "regressions"):
        proof_id = await deliver(
            u,
            c,
            Attest(
                action="attest",
                reason=x.reason,
                target=t.id,
                environment=d.environment,
                artifact=d.artifact,
                purpose=purpose,
            ),
        )
        checks[purpose] = Check(
            outcome=x.outcome if purpose == "expected" else ("PASSED" if passed else "FAILED"),
            method=f"Staff inspection of isolated execution {observation['operation']}",
            evidence=proof_id["evidence"],
        )
    return await validate(
        u, c, Verify(action="validate", binding=x.binding, reason=x.reason, checks=checks)
    )


async def validate(u: Unit, c: Case, x: Verify | Feedback) -> Payload:
    issue = await fetch(u.db, u.access, u.issue)
    t = await head(u, c)
    d = await delivery(u, t) if t else None
    if not d or not t or d.binding != x.binding:
        raise Failure(409, "stale_delivery")
    await valid_target(u, c, t)
    await proof(u, t, d.proof, d.environment, d.artifact, "delivery")
    v = await outcome(u, d)
    if isinstance(x, Feedback):
        if u.actor != issue.reported_by:
            raise Failure(403, "requester_required")
        if not v or v.id != x.request or v.outcome != "PASSED" or issue.status != "VALIDATING":
            raise Failure(409, "validation_required")
        await u.insert(Response(**u.keys, validation_id=v.id, outcome=x.outcome, reason=x.reason))
        for b in await open_blocks(u):
            if b.category == "VALIDATION":
                await resolve(u, c, b, "Bound requester response")
        if x.outcome != "RESOLVED":
            await block(
                u,
                c,
                "VALIDATION_FAILED",
                "feedback",
                "Requester has not confirmed resolution.",
                c.owner,
            )
        await record(
            u,
            c,
            "FEEDBACK",
            x.reason,
            status="VALIDATING" if x.outcome == "RESOLVED" else "BLOCKED",
            request=str(v.id),
            outcome=x.outcome,
        )
        return dict(outcome=x.outcome)
    await responsible(u, c)
    if (
        v
        or set(x.checks) != t.definition["criteria"].keys()
        or x.measures.keys() != t.definition["metrics"].keys()
    ):
        raise Failure(409, "coverage_required")
    observation = await measured(u, t, d)
    if observation and (
        not observation.get("original_observation") or observation.get("cleanup") != "clean"
    ):
        raise Failure(409, "delivery_proof_missing")
    if (
        observation
        and observation.get("matched") is not True
        and x.checks["expected"].outcome == "PASSED"
    ):
        raise Failure(409, "original_outcome_mismatch")
    success = True
    for key, test in x.checks.items():
        await proof(u, t, test.evidence, d.environment, d.artifact, key)
        success = success and test.outcome == "PASSED"
    for key, m in x.measures.items():
        spec = t.definition["metrics"][key]
        await proof(u, t, m.evidence, d.environment, d.artifact, "metric." + key)
        if (
            m.start < d.created_at
            or m.start >= m.end
            or m.end > await clock(u.db)
            or spec["unit"] != m.unit
            or spec["population"] != m.population
        ):
            raise Failure(409, "measurement_pending")
        try:
            start, end = map(date.fromisoformat, spec["window"].split("/"))
        except (ValueError, KeyError):
            raise Failure(409, "measurement_plan_required") from None
        if end <= start or m.end - m.start < end - start:
            raise Failure(409, "measurement_pending")
        # Direction is derived only for a numeric, non-degenerate baseline and target.
        base, goal = spec["value"], spec["target"]
        if spec.get("baseline") != "observed" or base is None or goal is None or base == goal:
            raise Failure(409, "measurement_plan_required")
        success = success and m.met and (m.observed <= goal if base > goal else m.observed >= goal)
    result = "PASSED" if success else "FAILED"
    v = await u.insert(
        Validation(**u.keys, delivery_id=d.id, outcome=result, data=x.model_dump(mode="json"))
    )
    for b in await open_blocks(u):
        if b.category == "MEASUREMENT":
            await resolve(u, c, b, "Measurement recorded")
    await record(
        u,
        c,
        "VALIDATION",
        x.reason,
        status="VALIDATING" if success else "BLOCKED",
        request=str(v.id),
        outcome=result,
    )
    if success:
        await block(
            u, c, "VALIDATION", "feedback", "Awaiting requester confirmation.", issue.reported_by
        )
    else:
        await block(
            u, c, "VALIDATION_FAILED", "failed", "Acceptance failed or incomplete.", c.owner
        )
    return dict(outcome=result, request=v.id)


async def findings(u: Unit, c: Case) -> Payload:
    reasons = []
    t = await head(u, c)
    d = await delivery(u, t) if t else None
    v = await outcome(u, d) if d else None
    response = (
        await u.db.scalar(scoped(u, Response).where(Response.validation_id == v.id)) if v else None
    )
    if not c.owner or await active_role(u, c.owner) not in STAFF:
        reasons.append("active_owner_required")
    if not t or not d:
        reasons.append("delivery_required")
    else:
        try:
            await valid_target(u, c, t)
            await proof(u, t, d.proof, d.environment, d.artifact, "delivery")
            if v:
                if await active_role(u, v.actor_id) not in STAFF:
                    reasons.append("validator_revoked")
                for k, check in v.data["checks"].items():
                    await proof(u, t, UUID(check["evidence"]), d.environment, d.artifact, k)
                for k, m in v.data["measures"].items():
                    await proof(u, t, UUID(m["evidence"]), d.environment, d.artifact, "metric." + k)
        except Failure as exc:
            reasons.append(exc.code)
    if not v or v.outcome != "PASSED":
        reasons.append("verification_required")
    if (
        not response
        or response.outcome != "RESOLVED"
        or not await active_role(u, response.actor_id)
    ):
        reasons.append("requester_confirmation_required")
    if await u.db.scalar(u.scoped(Conflict).where(Conflict.resolution.is_(None)).limit(1)):
        reasons.append("open_conflict")
    if await u.db.scalar(scoped(u, Run).where(Run.status.in_(ACTIVE)).limit(1)):
        reasons.append("active_investigation")
    if await u.db.scalar(
        scoped(u, Job)
        .where(Job.cycle == c.cycle, Job.state.in_(("PAUSED", "DEAD_LETTER")))
        .limit(1)
    ):
        reasons.append("job_attention_required")
    if await open_blocks(u):
        reasons.append("active_blockers")
    if (await fetch(u.db, u.access, u.issue)).status != "VALIDATING":
        reasons.append("not_validating")
    return dict(
        can_close=not reasons,
        blocking_reasons=reasons,
        target=t.id if t else None,
        definition=t.definition if t else None,
        measurement=await measured(u, t, d) if t and d else None,
        delivery=d.id if d else None,
        receipt=dict(
            artifact=d.artifact, environment=d.environment, evidence=d.proof, at=d.created_at
        )
        if d
        else None,
        verification=dict(outcome=v.outcome, at=v.created_at, **v.data) if v else None,
        binding=d.binding if d else None,
        request=v.id if v and v.outcome == "PASSED" else None,
        feedback=response.outcome if response else None,
    )
