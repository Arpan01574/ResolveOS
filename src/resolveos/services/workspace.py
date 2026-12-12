"""Navigation projections only. Every detail and decision still goes through its service."""

from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveos.agent.models import Interrupt, Payload, Progress, Run
from resolveos.agent.tools import INTERNAL
from resolveos.auth.permissions import Access, Permission
from resolveos.domain.enums import Role
from resolveos.domain.schemas import IssueView, Page
from resolveos.flow.models import Case
from resolveos.persistence.issues import visible
from resolveos.persistence.models import Issue, Membership, Organization, User
from resolveos.product.models import Mandate, Review


async def directory(db: AsyncSession, access: Access) -> Payload:
    org = access.organization_id
    name = await db.scalar(select(Organization.name).where(Organization.id == org))
    members = []
    if access.allows(Permission.ISSUE_AUDIT_READ):
        rows = await db.execute(
            select(User.id, User.full_name, Membership.role)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.organization_id == org, User.is_active, Membership.is_active)
            .order_by(User.full_name, User.id)
            .limit(200)
        )
        members = [dict(id=r.id, name=r.full_name, role=r.role) for r in rows]
    return dict(name=name, members=members)


class Filter(Page):
    search: str = Field("", max_length=200)
    state: str = Field("", max_length=64)
    classification: str = Field("", max_length=64)
    owner: UUID | None = None
    issue: UUID | None = None
    sort: Literal["updated", "oldest", "title"] = "updated"
    pending: bool = False
    mine: bool = False


async def index(db: AsyncSession, a: Access, q: Filter) -> Payload:
    org = a.organization_id
    staff = a.allows(Permission.ISSUE_AUDIT_READ)
    base = visible(a)
    if q.issue:
        base = base.where(Issue.id == q.issue)
    if q.search:
        base = base.where(Issue.title.icontains(q.search, autoescape=True))
    if q.state:
        base = base.where(Issue.status == q.state)
    if q.classification:
        base = base.where(Issue.classification == q.classification)
    if q.mine:
        base = base.where(Issue.reported_by == a.user_id)
    if staff and q.owner:
        base = base.where(
            Issue.id.in_(
                select(Case.issue_id).where(Case.organization_id == org, Case.owner == q.owner)
            )
        )

    # Actor access follows get_run, even after a role downgrade. Only the category
    # of a shared review enters the index. Never return a prompt, decision or token.
    own = Run.actor_id == a.user_id
    if not staff:
        for capability in INTERNAL:
            own = and_(own, ~Run.capabilities.contains([capability]))
    allowed = own
    if staff:
        allowed = or_(allowed, Interrupt.category.in_(("PATCH", "PRD")))
    elif a.role == Role.STAKEHOLDER:
        current = (
            select(func.max(Mandate.generation))
            .where(Mandate.organization_id == org, Mandate.issue_id == Issue.id)
            .correlate(Issue)
            .scalar_subquery()
        )
        shared = (
            select(Review.id)
            .join(Mandate, Review.mandate_id == Mandate.id)
            .join(
                Progress,
                and_(
                    Progress.organization_id == org,
                    Progress.issue_id == Issue.id,
                    Progress.kind == "PRD_DISCLOSED",
                    Progress.detail["digest"].as_string() == Review.digest,
                    Progress.detail["mandate"].as_string() == cast(Mandate.id, String),
                ),
            )
            .where(
                Review.interrupt_id == Interrupt.id,
                Review.issue_id == Issue.id,
                Review.organization_id == org,
                Mandate.issue_id == Issue.id,
                Mandate.organization_id == org,
                Mandate.generation == current,
                Mandate.reviewer == a.user_id,
            )
            .correlate(Issue, Interrupt)
            .exists()
        )
        allowed = or_(allowed, and_(Interrupt.category == "PRD", shared))
    waiting = (
        select(Interrupt.category)
        .join(Run, Run.id == Interrupt.run_id)
        .where(
            Run.organization_id == org,
            Run.issue_id == Issue.id,
            Interrupt.organization_id == org,
            Interrupt.issue_id == Issue.id,
            Interrupt.status == "PENDING",
            allowed,
        )
        .correlate(Issue)
        .limit(1)
        .scalar_subquery()
    )
    if q.pending:
        base = base.where(waiting.is_not(None))
    counts = await db.execute(
        base.with_only_columns(Issue.status, func.count(Issue.id), func.count(waiting)).group_by(
            Issue.status
        )
    )
    totals = {}
    pending = 0
    for state, count, needed in counts:
        totals[state] = count
        pending += needed
    records = (
        await db.execute(
            base.add_columns(waiting.label("waiting"))
            .order_by(
                {
                    "updated": Issue.updated_at.desc(),
                    "oldest": Issue.created_at,
                    "title": Issue.title,
                }[q.sort],
                Issue.id,
            )
            .limit(q.limit)
            .offset(q.offset)
        )
    ).all()
    ids = [r[0].id for r in records]
    owners: dict[UUID, UUID | None] = {}
    repairs: dict[UUID, UUID] = {}
    if staff and ids:
        for key, actor in await db.execute(
            select(Case.issue_id, Case.owner).where(
                Case.organization_id == org, Case.issue_id.in_(ids)
            )
        ):
            owners[key] = actor
        for key, rid in await db.execute(
            select(Run.issue_id, Run.id)
            .where(
                Run.organization_id == org,
                Run.issue_id.in_(ids),
                Run.capabilities.contains(["repair"]),
            )
            .distinct(Run.issue_id)
            .order_by(Run.issue_id, Run.created_at.desc())
        ):
            repairs[key] = rid
    items = [
        IssueView.model_validate(row).model_dump()
        | dict(waiting=w, owner=owners.get(row.id), repair=repairs.get(row.id))
        for row, w in records
    ]
    return dict(items=items, total=sum(totals.values()), states=totals, pending=pending)
