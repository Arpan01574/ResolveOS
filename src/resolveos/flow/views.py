"""Project from current issue visibility. Restricted details never enter requester messages."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveos.agent.models import Payload
from resolveos.auth.permissions import Access
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.models import Private
from resolveos.memory.store import Store, Unit
from resolveos.persistence.issues import fetch, visible
from resolveos.persistence.models import Issue
from resolveos.product.repository import latest, scoped
from resolveos.product.tickets import tickets

from .contracts import Inspect
from .core import MESSAGES, STAFF, case, required
from .models import Attempt, Block, Change, Job, Notice, Relation
from .queue import clock
from .validation import findings


async def progress(u: Unit) -> Payload:
    issue = await fetch(u.db, u.access, u.issue)
    c = await case(u)
    milestones = []
    if c:
        events = await u.db.scalars(
            scoped(u, Change)
            .where(Change.before != Change.after)
            .order_by(Change.sequence.desc())
            .limit(8)
        )
        milestones = [
            dict(status=e.after, update=MESSAGES[e.after], at=e.created_at.isoformat())
            for e in events
        ]
    return dict(
        milestones=milestones,
        enrolled=bool(c),
        status=issue.status,
        update=MESSAGES.get(issue.status, "Under review."),
        sequence=c.sequence if c else 0,
        cycle=c.cycle if c else None,
    )


def fields(row: Private) -> Payload:
    return {
        k: v
        for k, v in vars(row).items()
        if not k.startswith("_") and k not in {"organization_id", "campaign"}
    }


async def inspect(store: Store, q: Inspect) -> Payload:
    async with store.transaction("flow_view") as u:
        if q.view == "progress":
            result = await progress(u)
            if result["enrolled"] and u.access.role in STAFF:
                result["owner"] = (await required(u)).owner
            return result
        c = await required(u)
        if q.view == "validation":
            issue = await fetch(u.db, u.access, u.issue)
            if u.access.role not in STAFF and issue.reported_by != u.actor:
                raise Failure(403, "forbidden")
            report = await findings(u, c)
            if u.access.role not in STAFF:
                return {k: report[k] for k in ("binding", "request", "feedback")}
            return report
        u.require(*STAFF)
        if q.view == "history_sources":
            from resolveos.memory.models import Document

            from .history import authorized, origin

            u.require(Role.ADMIN)
            available = []
            prior = await authorized(u)
            docs = await u.db.scalars(
                select(Document)
                .where(
                    Document.organization_id == u.org,
                    Document.issue_id != u.issue,
                    Document.origin.in_(("review", "reviewed_prd")),
                    Document.category.in_(("lesson", "product")),
                )
                .order_by(Document.created_at.desc())
                .offset(q.offset)
                .limit(min(q.limit, 20))
            )
            for doc in docs:
                if not doc.issue_id:
                    continue
                try:
                    await origin(u, doc.issue_id, doc.id)
                except Failure:
                    continue
                available.append(
                    dict(
                        document=doc.id,
                        source=doc.issue_id,
                        title=doc.title,
                        excerpt=doc.body[:160],
                    )
                )
            return dict(
                available=available,
                selected=dict(source=prior[0].issue, document=prior[1]) if prior else None,
            )
        if q.view == "tickets":
            row = await latest(u)
            return dict(
                tickets=(await tickets(u, row))[q.offset : q.offset + q.limit] if row else []
            )
        if q.view in {"jobs", "attempts", "followups", "dead"}:
            u.require(Role.ADMIN)
        table: type[Private] = {
            "blockers": Block,
            "links": Relation,
            "jobs": Job,
            "attempts": Attempt,
            "followups": Job,
            "dead": Job,
        }.get(q.view, Change)
        stmt = scoped(u, table)
        if q.view == "followups":
            stmt = stmt.where(Job.kind == "REMIND")
        if q.view == "dead":
            stmt = stmt.where(Job.state.in_(("DEAD_LETTER", "PAUSED")))
        if q.view == "lessons":
            stmt = stmt.where(Change.kind.in_(("LEARNING_CANDIDATE", "PROMOTED", "REOPENED")))
        if q.view == "remote":
            stmt = stmt.where(Change.kind == "PULL_OBSERVED")
        order = Change.sequence if table is Change else table.created_at
        rows = await u.db.scalars(
            stmt.order_by(order.desc(), table.id).limit(q.limit).offset(q.offset)
        )
        result = {q.view: [fields(row) for row in rows]}
        if q.view == "lessons" and u.access.role == Role.ADMIN:
            from resolveos.memory.models import Record

            for entry in result["lessons"]:
                if entry["kind"] == "LEARNING_CANDIDATE":
                    candidate = await u.get(Record, UUID(entry["detail"]["candidate"]))
                    entry["review"] = {
                        "body": candidate.body,
                        "state": candidate.state,
                        "cycle": c.cycle,
                    }
        if q.view == "links":
            for link in result["links"]:
                related = await fetch(u.db, u.access, link["related"])
                link["status"] = related.status
        if q.view == "followups":
            for item in result["followups"]:
                b = await u.db.scalar(scoped(u, Block).where(Block.id == item["blocker_id"]))
                if b:
                    message = await u.db.scalar(
                        scoped(u, Notice).where(Notice.key == f"reminder/{b.id}/{item['ordinal']}")
                    )
                    item.update(
                        recipient=b.responsible,
                        reason=b.category,
                        notice=message.id if message else None,
                    )
        if q.view == "remote":
            job = await u.db.scalar(
                scoped(u, Job).where(Job.kind == "POLL").order_by(Job.created_at.desc()).limit(1)
            )
            result.update(
                unknown=not result["remote"]
                or not job
                or bool(job.error)
                or job.state == "CANCELLED"
                or job.due < await clock(u.db)
                and job.state != "SUCCEEDED"
            )
        return result


def inbox(access: Access) -> Any:
    return select(Notice).where(
        Notice.organization_id == access.organization_id,
        Notice.recipient == access.user_id,
        Notice.issue_id.in_(visible(access).with_only_columns(Issue.id)),
    )


async def notifications(
    db: AsyncSession, access: Access, limit: int, offset: int, issue: UUID | None = None
) -> Payload:
    stmt = inbox(access)
    if issue:
        stmt = stmt.where(Notice.issue_id == issue)
    unread = await db.scalar(
        stmt.where(Notice.read_at.is_(None)).with_only_columns(func.count(Notice.id))
    )
    items = await db.scalars(
        stmt.order_by(Notice.created_at.desc(), Notice.id).limit(limit).offset(offset)
    )
    return dict(
        unread=unread,
        items=[
            dict(
                id=n.id,
                issue=n.issue_id,
                category=n.category,
                message=n.message,
                created=n.created_at,
                read=n.read_at,
            )
            for n in items
        ],
    )


async def mark(db: AsyncSession, access: Access, ref: UUID) -> Payload:
    n = await db.scalar(inbox(access).where(Notice.id == ref).with_for_update())
    if not n:
        raise Failure(404, "not_found")
    if not n.read_at:
        n.read_at = await clock(db)
    return dict(read=n.read_at)
