"""Bind an independent product review to the current document and original evidence."""

import json
from typing import Any
from uuid import UUID

from resolveos.agent.contracts import Call
from resolveos.agent.dispatch import distinct_keys
from resolveos.agent.models import Action
from resolveos.agent.service import get_run
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.contracts import digest, safe
from resolveos.memory.store import Unit
from resolveos.persistence.models import Message

from .contracts import Document, Proposal, Target, fingerprint
from .evidence import READS
from .repository import current, get, verify
from .revisions import assess


async def review_context(u: Unit, rid: UUID, action: Call) -> dict[str, Any]:
    """Never trust a model-supplied document or a recent status receipt as the PRD."""
    u.require(Role.ADMIN, Role.ENGINEER)
    run = await get_run(u, rid)
    if "product" not in run.capabilities or action.tool not in {"product_review", "ticket_plan"}:
        raise Failure(403, "product_run_required")
    json.loads(action.arguments, object_pairs_hook=distinct_keys)
    schema = Proposal if action.tool == "ticket_plan" else Target
    target = schema.model_validate_json(action.arguments, strict=True)
    row = await current(u, target.number, target.digest)
    doc = verify(row)
    checks = await assess(u, row)
    if not checks.ready or doc.reviewer == u.actor:
        raise Failure(409, "not_reviewable")
    return dict(
        number=row.number,
        digest=row.digest,
        document=row.document,
        sources=await original_sources(u, doc),
        warnings=checks.warnings,
    )


async def original_sources(u: Unit, doc: Document) -> dict[str, Any]:
    sources: dict[str, Any] = {}
    for ref, cite in doc.sources.items():
        if cite.kind == "message":
            m = await u.get(Message, ref)
            if m.actor_user_id != cite.actor or digest(safe(m.content)) != cite.digest:
                raise Failure(409, "stale_source")
            sources[str(ref)] = m.content
        else:
            a = await get(u, Action, ref)
            data = a.observation.get("data")
            if (
                cite.kind not in READS
                or a.status != "SUCCEEDED"
                or not a.finished
                or a.actor_id != cite.actor
                or a.observation.get("truncated")
                or (a.decision or {}).get("action", {}).get("tool") != cite.kind
                or not data
                or fingerprint(data) != cite.digest
            ):
                raise Failure(409, "stale_source")
            sources[str(ref)] = data
    return sources
