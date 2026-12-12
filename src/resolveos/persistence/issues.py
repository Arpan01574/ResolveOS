from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveos.auth.permissions import Access, Permission
from resolveos.core.errors import Failure
from resolveos.domain.schemas import Page
from resolveos.persistence.models import Event, Issue, Message


def visible(access: Access) -> Select[tuple[Issue]]:
    query = select(Issue).where(Issue.organization_id == access.organization_id)
    if access.allows(Permission.ISSUE_READ_ALL):
        return query
    access.require(Permission.ISSUE_READ_OWN)
    return query.where(Issue.reported_by == access.user_id)


async def listing(db: AsyncSession, access: Access, page: Page) -> list[Issue]:
    query = visible(access).order_by(Issue.created_at.desc(), Issue.id.desc())
    return list(await db.scalars(query.limit(page.limit).offset(page.offset)))


async def fetch(db: AsyncSession, access: Access, issue_id: UUID, *, lock: bool = False) -> Issue:
    query = visible(access).where(Issue.id == issue_id)
    issue = await db.scalar(query.with_for_update() if lock else query)
    if issue is None:
        raise Failure(404, "not_found")
    return issue


async def history[T: (Event, Message)](
    db: AsyncSession, access: Access, issue_id: UUID, page: Page, model: type[T]
) -> list[T]:
    if model is Event:
        access.require(Permission.ISSUE_AUDIT_READ)
    await fetch(db, access, issue_id)
    query = (
        select(model)
        .where(model.organization_id == access.organization_id, model.issue_id == issue_id)
        .order_by(model.sequence_number)
    )
    return list(await db.scalars(query.limit(page.limit).offset(page.offset)))
