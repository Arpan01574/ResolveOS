"""Resolve model references against immutable messages and successful scoped observations."""

import re
from uuid import UUID

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import aliased

from resolveos.agent.models import Action
from resolveos.core.errors import Failure
from resolveos.memory.contracts import Approval, digest, safe
from resolveos.memory.core import from_message
from resolveos.memory.models import Document as Knowledge
from resolveos.memory.store import Unit
from resolveos.persistence.models import Message

from .contracts import Citation, Position, Sections, fingerprint
from .repository import scoped
from .validation import sources

READS = {
    "productivity",
    "policies",
    "eligibility",
    "breakdown",
    "archive",
    "repo_metadata",
    "repo_search",
    "repo_read",
    "repo_files",
    "dashboard",
    "audit",
}


async def collect(
    u: Unit, s: Sections, positions: dict[UUID, Position], report: Message
) -> dict[UUID, Citation]:
    refs = sources(s) | {p.message for p in positions.values()} | {report.id}
    if len(refs) > 64:
        raise Failure(422, "source_limit")
    messages = {m.id: m for m in await u.db.scalars(u.scoped(Message).where(Message.id.in_(refs)))}
    if s.discovery and any(p.message not in messages for p in s.discovery.stakeholders):
        raise Failure(422, "invalid_stakeholder")
    result = {}
    for msg in messages.values():
        await from_message(u, msg)
        result[msg.id] = Citation(
            kind="message",
            actor=msg.actor_user_id,
            at=msg.created_at.isoformat(),
            digest=digest(safe(msg.content)),
        )
    observations = {}
    for a in await u.db.scalars(
        scoped(u, Action).where(Action.id.in_(refs), Action.status == "SUCCEEDED")
    ):
        kind = (a.decision or {}).get("action", {}).get("tool")
        data = a.observation.get("data", {})
        if not a.finished or kind not in READS or not data or a.observation.get("truncated"):
            raise Failure(422, "invalid_observation")
        if kind == "archive" and not any(
            h.get("active") and h.get("parent") for h in data.get("hits", [])
        ):
            raise Failure(422, "inactive_sources")
        observations[a.id] = data
        result[a.id] = Citation(
            kind=kind,
            documents=[
                UUID(h["parent"])
                for h in data.get("hits", [])
                if h.get("active") and h.get("parent")
            ]
            if kind == "archive"
            else [],
            actor=a.actor_id,
            at=a.finished.isoformat(),
            digest=fingerprint(data),
            scope=data.get("scope", {}) if kind == "productivity" else {},
        )
    if refs != result.keys():
        raise Failure(422, "unknown_source")
    for m in s.metrics.values():
        if m.source is None:
            continue
        if m.baseline == "reported":
            if (
                m.source not in messages
                or m.value is None
                or not re.search(
                    r"(?<![\d.])" + re.escape(f"{m.value:g}") + r"(?!\d|\.\d)",
                    messages[m.source].content,
                )
            ):
                raise Failure(422, "unattributed_baseline")
            continue
        field = m.field or ""
        cite = result[m.source]
        scope = cite.scope
        if cite.kind != "productivity" or not scope:
            raise Failure(422, "unmeasured")
        raw = observations[m.source]["data"]
        value = raw.get(field)
        if field.startswith("activity_seconds."):
            value = raw["activity_seconds"].get(field.removeprefix("activity_seconds.").upper())
        unit = "seconds" if "seconds" in field else "count"
        if (
            m.window != f"{scope['start']}/{scope['end']}"
            or m.population != str(scope.get("agent_id") or "all agents")
            or m.unit != unit
            or value is None
            or isinstance(value, (dict, list, bool))
            or float(value) != m.value
        ):
            raise Failure(422, "baseline_mismatch")
    return result


async def inactive(u: Unit, citations: dict[UUID, Citation]) -> bool:
    ids = {i for c in citations.values() for i in c.documents}
    if not ids:
        return False
    newer = aliased(Knowledge)
    scope = or_(Knowledge.issue_id == u.issue, Knowledge.issue_id.is_(None))
    superseded = exists(
        select(newer.id).where(
            newer.organization_id == u.org,
            newer.issue_id.is_not_distinct_from(Knowledge.issue_id),
            newer.key == Knowledge.key,
            newer.version > Knowledge.version,
            newer.starts <= func.now(),
            newer.approval.in_([Approval.APPROVED, Approval.REVOKED]),
        )
    )
    active = await u.db.scalars(
        select(Knowledge.id).where(
            Knowledge.organization_id == u.org,
            scope,
            Knowledge.id.in_(ids),
            Knowledge.approval == Approval.APPROVED,
            Knowledge.starts <= func.now(),
            or_(Knowledge.ends.is_(None), Knowledge.ends > func.now()),
            ~superseded,
        )
    )
    return set(active) != ids
