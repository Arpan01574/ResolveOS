"""Pinned, read-only source evidence for an owner-confirmed engineering continuation."""

import json
from uuid import UUID

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.engineering.index import Inspect, inspect
from resolveos.engineering.registry import approved
from resolveos.memory.contracts import digest
from resolveos.memory.store import Unit
from resolveos.sandbox.workspace import Files

from .contracts import Call, Decision
from .models import Action, Payload, Run

type SourceRefs = tuple[tuple[str, str, str], ...]


def validate_source(row: Action, files: Files, version: int) -> tuple[str, str, str]:
    from .orchestration import enforce

    if (
        row.status != "SUCCEEDED"
        or not row.finished
        or row.source_version != version
        or row.observation.get("truncated")
        or not row.decision
    ):
        raise Failure(409, "stale_handoff")
    decision = Decision.model_validate(row.decision)
    enforce(decision, row.usage.get("checks", {}))
    if not isinstance(decision.action, Call) or decision.action.tool != "inspect_symbol":
        raise Failure(409, "stale_handoff")
    try:
        target = Inspect.model_validate_json(decision.action.arguments)
        current = inspect(files, target)
    except ValueError:
        raise Failure(409, "changed_evidence") from None
    recorded = json.dumps(row.observation.get("data"), sort_keys=True)
    if json.dumps(current, sort_keys=True) != recorded:
        raise Failure(409, "changed_evidence")
    return str(row.run_id), str(row.id), digest(recorded)


async def linked_sources(u: Unit, run: Run, baseline: str) -> list[Action]:
    """Resolve the immutable dispatch references, never append foreign journal steps."""
    from .intake import stamp

    dispatch = await stamp(u, run.id)
    if not dispatch or not (refs := dispatch.detail.get("source_refs")):
        return []
    if dispatch.detail.get("stage") != "engineering" or "repair" not in run.capabilities:
        raise Failure(409, "stale_handoff")
    files = approved(u, baseline)
    rows = await u.db.scalars(
        select(Action).where(
            Action.organization_id == u.org,
            Action.issue_id == u.issue,
            Action.actor_id == run.actor_id,
            Action.id.in_([UUID(ref[1]) for ref in refs]),
        )
    )
    found = {str(row.id): row for row in rows}
    if len(found) != len(refs):
        raise Failure(409, "changed_evidence")
    result = []
    for ref in refs:
        source = found[ref[1]]
        if validate_source(source, files, dispatch.detail["confirmed_version"]) != tuple(ref):
            raise Failure(409, "changed_evidence")
        result.append(source)
    return result


def source_context(rows: list[Action]) -> list[Payload]:
    """One complete copy per exact excerpt, with each original run and action addressable."""
    seen: dict[str, str] = {}
    result = []
    for row in rows:
        data = row.observation["data"]
        key = digest(json.dumps(data, sort_keys=True))
        if key in seen:
            compact: Payload = {"same_as": seen[key]}
        else:
            seen[key] = str(row.id)
            compact = {
                k: v for k, v in data.items() if k not in {"imports", "kind", "signature", "doc"}
            }
        result.append(
            dict(
                id=str(row.id),
                run=str(row.run_id),
                status=row.status,
                decision={
                    "action": {"kind": "CALL_TOOL", "tool": "inspect_symbol", "arguments": "{}"}
                },
                observation=dict(data=compact, trusted=False, truncated=False),
            )
        )
    return result
