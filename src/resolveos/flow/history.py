"""Explicit, document-specific reuse of reviewed history by staff on a related issue."""

import json
from dataclasses import replace
from uuid import UUID

from resolveos.auth.permissions import Permission
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.contracts import Approval, State
from resolveos.memory.evidence import document
from resolveos.memory.manager import MemoryManager
from resolveos.memory.models import Record
from resolveos.memory.retrieval import search
from resolveos.memory.sources import Hit, Query
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.product.governance import approved
from resolveos.product.repository import active_role, latest, scoped

from .contracts import UseHistory
from .core import STAFF, case, record
from .models import Case, Change


async def origin(u: Unit, source: UUID, ref: UUID) -> Unit:
    u.require(*STAFF)
    if source == u.issue or not u.access.allows(Permission.ISSUE_AUDIT_READ):
        raise Failure(403, "history_scope")
    issue = await fetch(u.db, u.access, source)
    prior = replace(u, issue=source)
    doc = await document(prior, ref)
    if (
        doc.issue_id != source
        or doc.approval != Approval.APPROVED
        or await active_role(u, doc.actor_id) != Role.ADMIN
    ):
        raise Failure(409, "history_inactive")
    if doc.origin == "review" and doc.category == "lesson" and doc.candidate_id:
        if (
            issue.status == "CLOSED"
            and (await prior.get(Record, doc.candidate_id)).state == State.SUPPORTED
        ):
            return prior
    if doc.origin == "reviewed_prd" and doc.category == "product":
        revision = await latest(prior)
        if revision and revision.digest == json.loads(doc.body)["digest"]:
            vote = await approved(prior, revision)
            if str(vote.id) == json.loads(doc.body)["decision"]:
                return prior
    raise Failure(409, "history_inactive")


async def grant(u: Unit, c: Case, x: UseHistory) -> dict[str, str]:
    u.require(Role.ADMIN)
    if x.action == "use_history":
        await origin(u, x.source, x.document)
    else:
        prior = await authorized(u)
        if not prior or (prior[0].issue, prior[1]) != (x.source, x.document):
            raise Failure(409, "history_inactive")
    item = await record(
        u,
        c,
        "HISTORY_SCOPE",
        x.reason,
        source=str(x.source),
        document=str(x.document),
        enabled=x.action == "use_history",
    )
    return {"decision": str(item.id)}


async def authorized(u: Unit) -> tuple[Unit, UUID] | None:
    if u.access.role not in STAFF or not (current := await case(u)):
        return None
    row = await u.db.scalar(
        scoped(u, Change)
        .where(Change.cycle == current.cycle, Change.kind == "HISTORY_SCOPE")
        .order_by(Change.sequence.desc())
        .limit(1)
    )
    if not row or not row.detail["enabled"] or await active_role(u, row.actor_id) != Role.ADMIN:
        return None
    ref = UUID(row.detail["document"])
    try:
        prior = await origin(u, UUID(row.detail["source"]), ref)
    except Failure:
        return None
    return prior, ref


async def lookup(u: Unit, memory: MemoryManager, query: Query) -> list[Hit]:
    # Deliberately separate from automatic context, indexing and policy retrieval.
    if query.policy or query.history or query.tier != "archive" or query.visibility:
        return []
    scope = await authorized(u)
    if not scope:
        return []
    prior, ref = scope
    source = await document(prior, ref)
    q = query.model_copy(update={"visibility": "issue", "category": source.category, "limit": 10})
    result = await search(prior, q, memory.provider, memory.ranking)
    return [h for h in result.hits if h.parent == ref and h.active][:1]


async def current(u: Unit, hits: list[dict[str, object]]) -> bool:
    for hit in hits:
        if hit.get("historical_source"):
            scope = await authorized(u)
            if (
                not scope
                or str(scope[0].issue) != hit["historical_source"]
                or str(scope[1]) != hit.get("parent")
            ):
                return False
    return True
