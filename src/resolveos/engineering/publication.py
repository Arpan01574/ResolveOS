"""Two-phase external operation with a read-only reconciliation path."""

import asyncio
from uuid import UUID

from sqlalchemy import select

from resolveos.agent.models import Interrupt, Run
from resolveos.agent.routing import PROFILE
from resolveos.agent.service import event
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.store import Store, Unit
from resolveos.product.repository import active_role

from .candidate import checked
from .github import GitHub
from .models import Details, Investigation, Publication
from .registry import entries
from .review import fingerprint, material
from .target import destination


async def find(u: Unit, rid: UUID) -> tuple[Run, Investigation, Publication]:
    u.require(Role.ADMIN, Role.ENGINEER)
    row = (
        await u.db.execute(
            select(Run, Investigation)
            .join(Investigation, Investigation.run_id == Run.id)
            .where(
                Run.id == rid,
                Run.issue_id == u.issue,
                Run.organization_id == u.org,
                Investigation.issue_id == u.issue,
                Investigation.organization_id == u.org,
            )
        )
    ).one_or_none()
    if not row:
        raise Failure(404, "not_found")
    r, i = row
    pubs = await entries(u, i, Publication)
    if not pubs:
        raise Failure(409, "review_required")
    return r, i, pubs[-1]


async def publish(store: Store, rid: UUID, *, poll: bool = False) -> Details:
    cfg = destination()
    async with store.transaction("publication_reserve", write=True) as u:
        r, i, p = await find(u, rid)
        if (
            cfg.publisher != u.actor
            or cfg.organization != u.org
            or r.model != PROFILE
            or r.status != "HANDOFF_REQUIRED"
        ):
            raise Failure(403, "publication_denied")
        approval = await u.db.scalar(
            select(Interrupt).where(
                Interrupt.organization_id == u.org,
                Interrupt.issue_id == u.issue,
                Interrupt.run_id == r.id,
                Interrupt.id == p.interrupt_id,
                Interrupt.status == "APPROVE",
                Interrupt.category == "PATCH",
            )
        )
        if (
            not approval
            or approval.binding != p.binding
            or cfg.target(u.org, u.issue, p.attempt_id) != p.target
        ):
            raise Failure(409, "approval_required")
        client = GitHub(cfg)
        prior = p.outcome.get("pull")
        if poll and not prior:
            raise Failure(409, "unpublished")
        if prior and not poll:
            return dict(status=p.status, pull=prior)
        reconcile = p.status in {"UNKNOWN_OUTCOME", "PUBLISHING"}
        if not poll:
            if not reconcile:
                reviewer = p.outcome.get("reviewer")
                if (
                    not reviewer
                    or UUID(reviewer) == r.actor_id
                    or await active_role(u, UUID(reviewer)) not in (Role.ADMIN, Role.ENGINEER)
                ):
                    raise Failure(403, "independent_human_required")
            if not reconcile and p.status != "APPROVE":
                raise Failure(409, "approval_required")
            a, v, data = await material(u, r, i)
            if (
                p.attempt_id != a.id
                or p.verification_id != v.id
                or p.review["material"] != data
                or p.binding != fingerprint(data)
                or p.target != data["destination"]
            ):
                raise Failure(409, "stale_approval")
            ws = checked(i, a)
            p.status = "PUBLISHING"
        key = p.binding
        target = p.target
        await event(
            u,
            r,
            "PUBLICATION_POLL" if poll else "PUBLICATION_RESERVED",
            key=key,
            reconcile=reconcile,
        )
    try:
        async with asyncio.timeout(75):
            pull = (
                await client.status(prior or {})
                if poll
                else await client.publish(ws, target, data["preview"], reconcile=reconcile)
            )
        error = None
    except (
        Failure,
        TimeoutError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
    ) as exc:
        error = exc.code if isinstance(exc, Failure) else "remote_unknown"
        pull = {}
    async with store.transaction("publication_observed", write=True) as u:
        r, i, p = await find(u, rid)
        if p.binding != key:
            raise Failure(409, "publication_changed")
        if pull:
            p.status = "PUBLISHED"
            p.outcome = p.outcome | dict(pull=pull, error=None)
        elif not p.outcome.get("pull"):
            p.status = "UNKNOWN_OUTCOME"
            p.outcome = p.outcome | dict(error=error)
        await event(u, r, "PUBLICATION_OBSERVED", key=key, status=p.status, error=error)
        return dict(status=p.status, pull=p.outcome.get("pull"), error=error)
