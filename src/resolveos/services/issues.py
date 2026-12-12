from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from resolveos.auth.permissions import Access, Permission
from resolveos.domain.enums import EventType
from resolveos.domain.schemas import Report
from resolveos.persistence.issues import fetch
from resolveos.persistence.models import Event, Issue, Message


async def _append(
    db: AsyncSession, issue: Issue, access: Access, content: str, kind: EventType, request_id: UUID
) -> Message:
    message = Message(
        organization_id=access.organization_id,
        issue_id=issue.id,
        actor_user_id=access.user_id,
        sequence_number=issue.version,
        content=content,
    )
    db.add(message)
    await db.flush()
    db.add(
        Event(
            organization_id=access.organization_id,
            issue_id=issue.id,
            actor_user_id=access.user_id,
            sequence_number=issue.version,
            event_type=kind,
            request_id=request_id,
        )
    )
    await db.flush()
    return message


async def create(db: AsyncSession, access: Access, data: Report, request_id: UUID) -> Issue:
    access.require(Permission.ISSUE_CREATE)
    issue = Issue(
        organization_id=access.organization_id, reported_by=access.user_id, title=data.title
    )
    db.add(issue)
    await db.flush()
    await _append(db, issue, access, data.problem_statement, EventType.CREATED, request_id)
    from resolveos.flow.contracts import Settings

    if Settings().auto_org == access.organization_id:
        from resolveos.flow.core import enroll
        from resolveos.memory.store import Unit

        await enroll(Unit(db, access, issue.id, {}), None, "Organization intake policy")
    return issue


async def reply(
    db: AsyncSession, access: Access, issue_id: UUID, content: str, request_id: UUID
) -> Message:
    access.require(Permission.ISSUE_MESSAGE_WRITE)
    issue = await fetch(db, access, issue_id, lock=True)
    issue.version += 1
    return await _append(db, issue, access, content, EventType.MESSAGE, request_id)
