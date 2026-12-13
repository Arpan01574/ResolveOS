"""ResolveCore product handlers. No actor, approval or execution tool is delegated."""

from pydantic import BaseModel

from resolveos.agent.models import Payload
from resolveos.agent.service import get_run
from resolveos.agent.tools import Scope
from resolveos.core.errors import Failure
from resolveos.memory.store import Unit

from .contracts import Edit, Inspect, Proposal, Target, canonical
from .governance import request
from .repository import latest
from .revisions import save
from .tickets import propose
from .views import View, read, status

INSTRUCTIONS = """You are performing issue-scoped product discovery. Use only available tools.
Separate the reported solution from the underlying problem. Retrieve relevant previous answers,
policy, workflow, CRM data and existing capabilities before requesting missing human judgments.
Use read-only repository tools for feasibility. An existing capability or duplicate may need no build.
Compare alternatives including a non-AI option. Keep hypotheses and unknowns explicit. Never
invent measurements, stakeholders or approvals. Never send technical excerpts to business users.
Use product_inspect view=schema key=discovery|solution|requirements|metrics|positions|tickets
for field contracts. product_edit merges named sections, replacing each supplied section in full.
Use stable lower-case keys. Sources are exact message or successful tool action UUIDs.
Observed productivity metrics use the returned start/end joined by '/', all agents or the agent UUID,
count or seconds and an exact field (activity_seconds.<lowercase activity> for nested values).
Represent disagreements as structured positions tied to message UUIDs. Never pick a winner.
Request human review only for current reviewable content. Cite relevant successful recent tool
actions for review and ticket proposals. Propose a scoped plan only after approval. Handoff to
an engineer for explicit release. Never claim delivery, approval or issue closure."""


def contract(key: str) -> Payload:
    schema = (Proposal if key == "tickets" else Edit).model_json_schema()
    defs = schema["$defs"]
    name = {
        "discovery": "Discovery",
        "solution": "Solution",
        "metrics": "Metric",
        "requirements": "Requirement",
        "positions": "Position",
        "tickets": "Work",
    }.get(key)
    if not name:
        raise Failure(422, "unknown_section")
    used = {name: defs[name]}
    while True:
        more = {
            k: v
            for k, v in defs.items()
            if k not in used and "#/$defs/" + k + '"' in canonical(used)
        }
        if not more:
            return dict(item=name, types=used)
        used.update(more)


async def inspect(u: Unit, x: Inspect) -> Payload:
    row = await latest(u, x.number if x.view != "compare" else None)
    if x.view == "status":
        return await status(u, row)
    if x.view == "schema":
        result: object = contract(x.key or "")
    elif not row:
        raise Failure(409, "no_revision")
    elif x.view in ("compare", "conflicts", "tickets", "trace"):
        result = await read(
            u,
            View.model_validate(
                dict(view=x.view, base=x.number if x.view == "compare" else None, number=row.number)
            ),
        )
    else:
        result = row.document.get(x.view, row.document["sections"].get(x.view))
        if x.key and isinstance(result, dict):
            result = result.get(x.key)
    raw = canonical(result)
    size = 1400
    if len(raw) <= size:
        return dict(result=result)
    return dict(
        page=raw[x.offset : x.offset + size],
        next=x.offset + size if len(raw) > x.offset + size else None,
    )


async def perform(c: Scope, args: BaseModel) -> Payload:
    u = c.unit
    if not c.run_id or not c.action_id or "product" not in c.allowed():
        raise Failure(403, "product_run_required")
    r = await get_run(u, c.run_id)
    if isinstance(args, Edit):
        return await status(u, await save(u, r, args))
    if isinstance(args, Inspect):
        return await inspect(u, args)
    if isinstance(args, Proposal):
        return await propose(u, r, args)
    if isinstance(args, Target):
        return await request(u, r, c.action_id, args)
    raise Failure(422, "invalid_arguments")
