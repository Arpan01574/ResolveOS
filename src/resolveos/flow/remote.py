"""Read-only monitoring of an already published, authorized engineering record."""

from uuid import UUID

from resolveos.agent.models import Interrupt, Payload
from resolveos.agent.routing import PROFILE
from resolveos.core.errors import Failure
from resolveos.engineering.github import GitHub
from resolveos.engineering.publication import find
from resolveos.engineering.target import destination
from resolveos.memory.store import Unit
from resolveos.product.repository import get, scoped

from .core import notify, record
from .models import Case, Change


async def authorize(u: Unit, rid: UUID) -> tuple[GitHub, Payload]:
    cfg = destination()
    run, _, pub = await find(u, rid)
    approval = await get(u, Interrupt, pub.interrupt_id)
    prior = pub.outcome.get("pull")
    if (
        cfg.publisher != u.actor
        or cfg.organization != u.org
        or run.model != PROFILE
        or pub.status != "PUBLISHED"
        or not prior
        or run.status != "HANDOFF_REQUIRED"
        or approval.status != "APPROVE"
        or approval.category != "PATCH"
        or approval.run_id != rid
        or approval.binding != pub.binding
        or cfg.target(u.org, u.issue, pub.attempt_id) != pub.target
        or prior.get("branch") != pub.target["branch"]
    ):
        raise Failure(403, "poll_denied")
    return GitHub(cfg), prior


def summary(result: Payload) -> Payload:
    if result["merged"] and result["state"] != "closed":
        raise Failure(409, "pull_mismatch")
    reviews = [r["state"] for r in result["reviews"] if r["current"]]
    return dict(
        number=result["number"],
        commit=result["commit"],
        draft=result["draft"],
        requested=result.get("review_requested"),
        approvals=reviews.count("APPROVED"),
        changes_requested=reviews.count("CHANGES_REQUESTED"),
        reviews_partial=result["reviews_may_be_partial"],
        state=result["state"],
        merged=result["merged"],
        merge_commit=result.get("merge_commit"),
        checks_unavailable=result.get("checks_unavailable", False),
        checks_partial=result.get("checks_may_be_partial", False),
        checks=[(i["conclusion"] or i["status"]) for i in result.get("checks", [])],
    )


async def observe(u: Unit, c: Case, rid: UUID, data: Payload) -> None:
    prior = await u.db.scalar(
        scoped(u, Change)
        .where(Change.kind == "PULL_OBSERVED", Change.detail["run"].as_string() == str(rid))
        .order_by(Change.sequence.desc())
        .limit(1)
    )
    if not prior or prior.detail["observation"] != data:
        event = await record(
            u, c, "PULL_OBSERVED", "Read-only remote observation", run=str(rid), observation=data
        )
        await notify(
            u,
            c.owner,
            str(event.id),
            "PULL_UPDATED",
            "Pull request state changed. Delivery remains a separate decision.",
        )
