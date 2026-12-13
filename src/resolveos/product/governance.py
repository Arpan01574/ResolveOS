"""A product interrupt can only be answered by its currently assigned human reviewer."""

from uuid import UUID

from resolveos.agent.contracts import Answer
from resolveos.agent.models import Interrupt, Payload, Progress, Run
from resolveos.agent.service import event, now
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.contracts import Source, safe
from resolveos.memory.evidence import capture
from resolveos.memory.store import Store, Unit
from resolveos.persistence.issues import fetch

from .contracts import Target, fingerprint
from .models import Decision, Review, Revision
from .repository import authority, current, get, last_decision, scoped
from .revisions import assess


async def request(u: Unit, r: Run, action: UUID, target: Target) -> Payload:
    row = await current(u, target.number, target.digest)
    m = await authority(u)
    if m.reviewer == r.actor_id or not (await assess(u, row)).ready:
        raise Failure(409, "not_reviewable")
    if await last_decision(u, row):
        raise Failure(409, "revision_decided")
    issue = await fetch(u.db, u.access, u.issue)
    version = await u.version()
    binding = fingerprint(
        [str(r.id), str(action), str(m.id), str(row.id), row.digest, issue.version, version]
    )
    r.waiting_since = now()
    r.status = "WAITING_FOR_REVIEW"
    prompt = f"Review PRD {row.product_id} revision {row.number} ({row.digest}), changes, evidence, risks and proposed targets or deferred measurements. Approve, reject, request changes or request information."
    i = await u.insert(
        Interrupt(
            **u.keys,
            run_id=r.id,
            action_id=action,
            category="PRD",
            key="product_review",
            prompt=prompt,
            version=issue.version,
            memory_version=version,
            binding=binding,
        )
    )
    await u.insert(
        Review(**u.keys, revision_id=row.id, mandate_id=m.id, interrupt_id=i.id, digest=row.digest)
    )
    await event(u, r, "PRD_APPROVAL_REQUESTED", number=row.number, interrupt=str(i.id))
    return dict(interrupt=str(i.id), number=row.number)


async def disclose(store: Store, target: Target) -> None:
    """Explicit human confirmation that the business document is safe to share."""
    async with store.transaction("release_business_document", write=True) as u:
        u.require(Role.ADMIN, Role.ENGINEER)
        row = await current(u, target.number, target.digest)
        m = await authority(u)
        await event(
            u, await get(u, Run, row.run_id), "PRD_DISCLOSED", digest=row.digest, mandate=str(m.id)
        )


async def readable(u: Unit, row: Revision) -> None:
    if u.access.role in (Role.ADMIN, Role.ENGINEER):
        return
    m = await authority(u, actor=True)
    if not await u.db.scalar(
        scoped(u, Progress).where(
            Progress.kind == "PRD_DISCLOSED",
            Progress.detail["digest"].as_string() == row.digest,
            Progress.detail["mandate"].as_string() == str(m.id),
        )
    ):
        raise Failure(403, "business_disclosure_required")


async def respond(u: Unit, r: Run, i: Interrupt, data: Answer) -> None:
    review = await u.db.scalar(scoped(u, Review).where(Review.interrupt_id == i.id))
    if not review or i.run_id != r.id:
        raise Failure(404, "not_found")
    await authority(u, review.mandate_id, actor=True)
    if (
        not data.response.strip()
        or data.choice not in {"APPROVE", "REJECT", "REQUEST_CHANGES", "REQUEST_INFORMATION"}
        or data.binding != i.binding
    ):
        raise Failure(409, "review_mismatch")
    reason = safe(data.response.strip())
    prior = await u.db.scalar(scoped(u, Decision).where(Decision.review_id == review.id))
    if prior and (prior.actor_id, prior.choice, prior.reason) == (u.actor, data.choice, reason):
        return
    if prior or i.status != "PENDING" or not r.waiting_since or r.status != "WAITING_FOR_REVIEW":
        raise Failure(409, "not_pending")
    row = await get(u, Revision, review.revision_id)
    await readable(u, row)
    await current(u, row.number, review.digest)
    if (
        i.memory_version != await u.version()
        or i.version != (await fetch(u.db, u.access, u.issue)).version
        or not (await assess(u, row)).ready
    ):
        raise Failure(409, "stale_review")
    decision = await u.insert(
        Decision(
            **u.keys,
            review_id=review.id,
            choice=data.choice,
            role=u.access.role.value,
            reason=reason,
        )
    )
    i.responded_at = now()
    i.status = "APPROVE" if data.choice == "APPROVE" else "DENY"
    r.deadline += i.responded_at - r.waiting_since
    r.waiting_since = None
    r.status = "RUNNING"
    r.spend = r.spend | dict(stalled=0)
    await event(
        u,
        r,
        "HUMAN_RESPONSE",
        interrupt=str(i.id),
        review=reason,
        choice=data.choice,
        reviewer=str(u.actor),
    )
    await event(u, r, "PRD_" + data.choice, number=row.number, decision=str(decision.id))
    ev = await capture(
        u,
        Source.EVENT,
        str(decision.id),
        f"PRD {row.number} {data.choice} by {u.actor}",
        "product_decision",
    )
    await u.log("product_decision", evidence_id=ev.id)


async def approved(u: Unit, row: Revision) -> Decision:
    d = await last_decision(u, row)
    if not d or d.choice != "APPROVE":
        raise Failure(409, "approval_required")
    review = await get(u, Review, d.review_id)
    m = await authority(u, review.mandate_id)
    if d.actor_id != m.reviewer or review.digest != row.digest or not (await assess(u, row)).ready:
        raise Failure(409, "obsolete_approval")
    return d


async def archive(store: Store, target: Target) -> UUID:
    """Publish a reviewed snapshot privately with a stable key and effective lineage."""
    from sqlalchemy import select

    from resolveos.memory.archive import Submission, ingest
    from resolveos.memory.contracts import Approval
    from resolveos.memory.models import Document as Knowledge

    from .contracts import canonical

    async with store.transaction("archive_product", write=True) as u:
        u.require(Role.ADMIN)
        row = await current(u, target.number, target.digest)
        decision = await approved(u, row)
        key = "prd." + row.product_id.hex
        last = await u.db.scalar(
            select(Knowledge)
            .where(
                Knowledge.organization_id == u.org,
                Knowledge.issue_id == u.issue,
                Knowledge.key == key,
                Knowledge.approval.in_((Approval.APPROVED, Approval.REVOKED)),
            )
            .order_by(Knowledge.version.desc())
            .limit(1)
        )
        body = canonical(
            dict(
                number=row.number,
                digest=row.digest,
                decision=str(decision.id),
                sections=row.document["sections"],
            )
        )
        receipt = await ingest(
            u,
            Submission(
                key=key,
                category="product",
                title=f"Approved PRD snapshot {row.number}",
                body=body,
                private=True,
                approval=Approval.APPROVED,
                starts=decision.created_at,
                replaces=last.id if last else None,
                format="txt",
            ),
            "reviewed_prd",
        )
        if not receipt.duplicate:
            await u.log("product_archive", reason=str(receipt.id))
            await event(u, await get(u, Run, row.run_id), "PRD_ARCHIVED", number=row.number)
        return receipt.id
