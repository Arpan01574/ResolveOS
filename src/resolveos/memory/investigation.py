"""Narrow transactional operations for the server-owned investigation journal."""

from uuid import UUID

from resolveos.auth.permissions import Permission
from resolveos.core.errors import Failure
from resolveos.persistence.models import Message

from .contracts import Kind
from .core import add, from_message, register, snapshot
from .models import Record
from .store import Unit


async def question(u: Unit, body: str) -> UUID:
    u.access.require(Permission.ISSUE_MESSAGE_WRITE)
    return (await add(u, Kind.QUESTION, body)).id


async def dispute(u: Unit, left: UUID, right: UUID, scope: str) -> UUID:
    u.access.require(Permission.ISSUE_AUDIT_READ)
    if left == right:
        raise Failure(422, "same_message")
    pair = []
    for ref in (left, right):
        message = await u.get(Message, ref)
        evidence = await from_message(u, message)
        row = await u.db.scalar(
            u.scoped(Record).where(
                Record.evidence_id == evidence.id,
                Record.actor_id == message.actor_user_id,
                Record.kind.in_([Kind.CLAIM, Kind.REQUIREMENT]),
                Record.body == evidence.body,
            )
        )
        if not row:
            row = await u.insert(
                Record(
                    organization_id=u.org,
                    issue_id=u.issue,
                    actor_id=message.actor_user_id,
                    body=evidence.body,
                    evidence_id=evidence.id,
                    kind=Kind.CLAIM,
                )
            )
            await u.log("attribute_claim", row)
        pair.append(row)
    conflict = await register(u, pair[0], pair[1], scope[:120])
    await snapshot(u)
    return conflict.id
