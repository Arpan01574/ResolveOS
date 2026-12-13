"""All product mutations run inside the shared issue lock."""

from uuid import UUID

from sqlalchemy import Select, select

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.models import Private
from resolveos.memory.store import Unit
from resolveos.persistence.models import Membership, User

from .contracts import Document, fingerprint
from .models import Decision, Mandate, Product, Review, Revision


def scoped[T: Private](u: Unit, t: type[T]) -> Select[tuple[T]]:
    return select(t).where(t.organization_id == u.org, t.issue_id == u.issue)


async def get[T: Private](u: Unit, t: type[T], ref: UUID) -> T:
    result: T | None = await u.db.scalar(scoped(u, t).where(t.id == ref))
    if result is None:
        raise Failure(404, "not_found")
    return result


async def product(u: Unit) -> Product:
    row = await u.db.scalar(scoped(u, Product))
    if not row:
        raise Failure(404, "no_product")
    return row


async def active_role(u: Unit, user: UUID) -> Role | None:
    role: Role | None = await u.db.scalar(
        select(Membership.role)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.organization_id == u.org,
            Membership.user_id == user,
            Membership.is_active,
            User.is_active,
        )
    )

    return role


async def mandate(u: Unit) -> Mandate | None:
    m: Mandate | None = await u.db.scalar(
        scoped(u, Mandate).order_by(Mandate.generation.desc()).limit(1)
    )
    return m


async def authority(u: Unit, ref: UUID | None = None, *, actor: bool = False) -> Mandate:
    m = await mandate(u)
    if (
        not m
        or not m.reviewer
        or (ref and ref != m.id)
        or (actor and u.actor != m.reviewer)
        or await active_role(u, m.reviewer) not in (Role.ADMIN, Role.STAKEHOLDER)
    ):
        raise Failure(403, "reviewer_required")
    return m


async def latest(u: Unit, number: int | None = None) -> Revision | None:
    query = scoped(u, Revision)
    if number is not None:
        query = query.where(Revision.number == number)
    row = await u.db.scalar(query.order_by(Revision.number.desc()).limit(1))
    if row is None and number is not None:
        raise Failure(404, "not_found")
    if row:
        verify(row)
    return row


def checksum(row: Revision) -> str:
    return fingerprint(
        dict(
            organization=str(row.organization_id),
            issue=str(row.issue_id),
            product=str(row.product_id),
            revision=str(row.id),
            parent=str(row.parent_id),
            number=row.number,
            reason=row.reason,
            content=row.document,
        )
    )


def verify(row: Revision) -> Document:
    if checksum(row) != row.digest:
        raise Failure(409, "revision_integrity")
    return Document.model_validate(row.document)


async def current(u: Unit, number: int, digest: str | None = None) -> Revision:
    row = await latest(u)
    if not row or row.number != number or digest and digest != row.digest:
        raise Failure(409, "stale_revision")
    return row


async def last_decision(
    u: Unit, rev: Revision | None = None, *, approved: bool = False
) -> Decision | None:
    ids = scoped(u, Review).with_only_columns(Review.id)
    if rev:
        ids = ids.where(Review.revision_id == rev.id)
    q = scoped(u, Decision).where(Decision.review_id.in_(ids))
    if approved:
        q = q.where(Decision.choice == "APPROVE")
    item: Decision | None = await u.db.scalar(q.order_by(Decision.created_at.desc()).limit(1))
    return item
