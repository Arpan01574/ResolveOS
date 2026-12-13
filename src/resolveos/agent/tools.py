"""ResolveGuard allowlist. Only trusted code builds definitions and invocation scope."""

import asyncio
import json
import os
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Literal, Self
from uuid import UUID, uuid4

import httpx
from pydantic import AwareDatetime, BaseModel, Field, ValidationError, model_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from resolveos.auth.permissions import Permission
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.engineering.contracts import Candidate, Hypothesis
from resolveos.engineering.index import Inspect, Locate
from resolveos.memory.contracts import Data, Kind, Proposal, State, Text, safe
from resolveos.memory.embeddings import Unavailable
from resolveos.memory.manager import MemoryManager
from resolveos.memory.sources import Query
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch
from resolveos.product.contracts import Edit, Target
from resolveos.product.contracts import Inspect as ProductInspect
from resolveos.product.contracts import Proposal as TicketPlan
from resolveos.sandbox.workspace import EXPORT, Workspace, snapshot

from .contracts import Call
from .diagnostics import check


class Empty(Data):
    pass


class Search(Data):
    query: str = Field(min_length=1, max_length=250)
    mode: Literal["auto", "exact", "lexical", "semantic", "hybrid"] = "auto"
    policy: bool = False


class Ref(Data):
    ref: UUID


class Log(Data):
    request_id: UUID


class ReportFilters(Data):
    start: date | None = None
    end: date | None = None
    agent_id: UUID | None = None

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        # Mirror explicit CollectCRM bounds without importing the optional CRM.
        # Leave missing dates to the configured report defaults.
        if (
            (self.start and not date(2000, 1, 1) <= self.start < date(2100, 1, 1))
            or (self.end and not date(2000, 1, 1) < self.end <= date(2100, 1, 1))
            or (self.start and self.end and not 1 <= (self.end - self.start).days <= 366)
        ):
            raise ValueError("Reports require 1 to 366 days with an exclusive end")
        return self


class At(Data):
    at: AwareDatetime


class File(Data):
    path: str = Field(max_length=128)
    offset: int = Field(0, ge=0, le=65536)


class Term(Data):
    term: str = Field(min_length=1, max_length=100)


class Note(Data):
    body: Text
    kind: Literal["hypothesis", "fact", "objective", "summary", "claim"] = "hypothesis"
    evidence_id: UUID | None = None


class Reject(Ref):
    reason: str = Field(min_length=1, max_length=120)
    evidence_id: UUID


class Observation(Data):
    data: dict[str, Any]
    truncated: bool = False
    trusted: Literal[False] = False


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: type[BaseModel]
    capability: str
    operation: str
    version: int = 1
    timeout: int = 8
    max_bytes: int = 4800
    approval: bool = False

    @property
    def effect(self) -> str:
        if self.capability in {"repair", "product"}:
            return self.operation
        return "internal_memory_write" if self.capability == "write" else "read_only"

    @property
    def risk(self) -> str:
        if self.capability in {"repair", "product"}:
            return "high" if self.effect != "read_only" else "internal"
        return "internal" if self.capability in INTERNAL else "low"

    @property
    def idempotent(self) -> bool:
        return self.effect == "read_only"

    async def execute(self, ctx: "Scope", args: BaseModel) -> Observation:
        async with asyncio.timeout(self.timeout):
            data = await dispatch(ctx, self, args)
            # Bound score precision before screening. Fractional digits can look like phone numbers.
            encoded = json.dumps(data, default=str, ensure_ascii=False, allow_nan=False)
            cleaned = json.loads(encoded, parse_float=lambda v: round(float(v), 6))
            raw = safe(json.dumps(cleaned, ensure_ascii=False))
            result = Observation(data=json.loads(raw))
            if len(result.model_dump_json().encode()) > self.max_bytes:
                # The excerpt is JSON nested inside a string. Reserve for escaping it.
                return Observation(
                    data={
                        "excerpt": raw.encode()[: (self.max_bytes - 200) // 2].decode(
                            errors="ignore"
                        )
                    },
                    truncated=True,
                )
            return result


INTERNAL = {"memory", "engineering", "write", "diagnostic"}
PUBLIC = {"issue", "archive", "crm", "flow"}
REGISTRY: dict[str, Tool] = {}


def register(name: str, description: str, schema: type[BaseModel], cap: str, op: str) -> None:
    if name in REGISTRY:
        raise ValueError("duplicate tool")
    REGISTRY[name] = Tool(name, description, schema, cap, op)


register("flow_status", "Read scoped lifecycle and public progress", Empty, "flow", "flow")
register("issue", "Issue state and report", Empty, "issue", "issue")
register("conversation", "Recent human messages with IDs", Empty, "issue", "messages")
register("duplicates", "Find possible related accessible issues", Search, "issue", "duplicates")
register(
    "archive",
    "Search effective shared knowledge. Use policy=true for approved rules",
    Search,
    "archive",
    "archive",
)
register("recall", "Search historical experience", Search, "memory", "recall")
register("core", "Read working records", Empty, "memory", "core")
register("evidence", "Retrieve original evidence by ID", Ref, "memory", "evidence")
register("questions", "Read previous questions and answers", Empty, "memory", "questions")
register("conflicts", "Unresolved disputes", Empty, "memory", "conflicts")
register("rejected", "Rejected hypotheses", Empty, "memory", "rejected")
register("page", "Page a record into context", Ref, "memory", "page")
register("note", "Add a proposed finding or hypothesis", Note, "write", "note")
register("reject", "Reject a hypothesis with evidence", Reject, "write", "reject")
register(
    "classification_history",
    "Previous proposals and dispositions",
    Empty,
    "memory",
    "classifications",
)
_diagnostics: list[tuple[str, type[BaseModel], str]] = [
    ("dashboard", ReportFilters, "Collection totals"),
    ("breakdown", ReportFilters, "Payment totals by status"),
    ("productivity", ReportFilters, "Aggregate productivity metrics"),
    ("policies", Empty, "Policy register"),
    ("eligibility", At, "Preview eligibility only"),
    ("logs", Log, "Bounded diagnostic events by request"),
    ("audit", ReportFilters, "Read-only independent payment audit"),
]
for _name, _schema, _description in _diagnostics:
    register(
        _name, _description, _schema, "diagnostic" if _name in ("logs", "audit") else "crm", "crm"
    )
_inspection: list[tuple[str, type[BaseModel]]] = [
    ("files", Empty),
    ("search", Term),
    ("read", File),
    ("metadata", Empty),
]
for _op, _input in _inspection:
    register("repo_" + _op, "Inspect approved CRM snapshot " + _op, _input, "engineering", "repo")

register("overview", "Revision and exported files", Empty, "repair", "read_only")
register("localize", "Rank likely symbols and lines by symptom", Locate, "repair", "read_only")
register(
    "inspect_symbol",
    "Source and possible dependencies by path:qualified_name",
    Inspect,
    "repair",
    "read_only",
)
register(
    "hypothesis",
    "Record a cause with cited source action",
    Hypothesis,
    "repair",
    "internal_memory_write",
)
register(
    "candidate",
    "Propose exact unique replacements from the original baseline",
    Candidate,
    "repair",
    "workspace_write",
)
register("candidate_diff", "Inspect latest diff", Empty, "repair", "read_only")
register("reproduce", "Reserve protected baseline execution", Empty, "repair", "isolated_execution")
register(
    "verify_candidate",
    "Reserve protected execution of latest patch",
    Empty,
    "repair",
    "isolated_execution",
)
register(
    "patch_review",
    "Request independent and human review of verified patch",
    Empty,
    "repair",
    "review_request",
)


register(
    "product_inspect",
    "Read status, revision section, schema, trace or comparison with earlier number",
    ProductInspect,
    "product",
    "read_only",
)
register(
    "product_edit",
    "Propose named sections at expected revision, with reason and optional stakeholder positions",
    Edit,
    "product",
    "revision_write",
)
register(
    "product_review",
    "Request human approval of exact reviewable PRD number and digest",
    Target,
    "product",
    "review_request",
)
register(
    "ticket_plan",
    "Validate engineering decomposition of approved PRD for human release",
    TicketPlan,
    "product",
    "plan_write",
)


@dataclass
class Scope:
    unit: Unit
    memory: MemoryManager
    delegated: set[str]
    crm_org: UUID | None
    history: list[dict[str, Any]]
    run_id: UUID | None = None
    action_id: UUID | None = None

    def allowed(self) -> set[str]:
        caps = PUBLIC.copy()
        if self.unit.access.allows(Permission.ISSUE_AUDIT_READ):
            caps.update(INTERNAL)
            if self.run_id and self.unit.access.role in (Role.ADMIN, Role.ENGINEER):
                caps.update({"repair", "product"})
        if self.unit.org != self.crm_org:
            caps -= {"crm", "diagnostic"}
        owner = os.getenv("RESOLVEOS_ENGINEERING_ORG")
        if owner and owner != str(self.unit.org):
            caps -= {"engineering", "repair"}
        return self.delegated & caps

    def discover(self) -> list[dict[str, Any]]:
        return [
            dict(name=t.name, description=t.description, parameters=t.schema.model_json_schema())
            for t in REGISTRY.values()
            if t.capability in self.allowed() and not t.approval
        ]

    def authorize(self, call: Call) -> tuple[Tool, BaseModel]:
        tool = REGISTRY.get(call.tool)
        if not tool or tool.capability not in self.allowed() or tool.approval:
            raise Failure(403, "permission_denied")
        try:
            args = tool.schema.model_validate_json(call.arguments)
            safe(args.model_dump_json())
            if isinstance(args, File) and args.path not in EXPORT:
                raise Failure(403, "protected_path")
            if (
                isinstance(args, ReportFilters)
                and args.agent_id
                and "diagnostic" not in self.allowed()
            ):
                raise Failure(403, "permission_denied")
            if isinstance(args, Search) and args.policy and tool.name != "archive":
                raise Failure(422, "invalid_arguments")
            return tool, args
        except ValueError:
            raise Failure(422, "invalid_arguments") from None


def route(value: str) -> Literal["exact", "lexical", "semantic", "hybrid"]:
    if re.fullmatch(r"[\w.-]*\d[\w.-]*", value):
        return "exact"
    if re.search(r"[_./]|[A-Z]{3,}", value):
        return "lexical" if len(value.split()) < 4 else "hybrid"
    return "semantic" if len(value.split()) >= 4 else "hybrid"


async def duplicates(ctx: Scope, arg: Search) -> dict[str, Any]:
    u = ctx.unit
    p = ctx.memory.provider
    vector = None
    try:
        vector = str((await p.embed([safe(arg.query)]))[0])
    except Unavailable:
        pass
    sql = """SELECT i.id,i.status,i.classification,left(m.content,250) AS symptom,
          ts_rank(to_tsvector('simple',m.content),plainto_tsquery('simple',:q)) AS lexical,
          1-(v.vector <=> CAST(:vec AS vector)) AS similarity,i.id::text=:q AS exact
        FROM issues i JOIN issue_messages m ON i.organization_id=m.organization_id AND i.id=m.issue_id AND m.sequence_number=1
        LEFT JOIN memory_vectors v ON v.organization_id=i.organization_id AND v.issue_id=i.id AND v.source='message'
          AND v.source_id=m.id AND v.model=:model AND v.digest=encode(sha256(convert_to(m.content,'UTF8')),'hex')
        WHERE i.organization_id=:org AND i.id<>:issue AND (:team OR i.reported_by=:uid)"""
    rows = await u.db.execute(
        text(
            "SELECT * FROM ("
            + sql
            + ") AS d WHERE exact OR lexical>0 OR similarity>0.45 ORDER BY exact DESC,lexical DESC,similarity DESC NULLS LAST,id LIMIT 5"
        ),
        dict(
            q=arg.query,
            vec=vector,
            model=p.model,
            org=u.org,
            issue=u.issue,
            team=u.access.allows(Permission.ISSUE_READ_ALL),
            uid=u.actor,
        ),
    )
    return {"candidates": [dict(r) for r in rows.mappings()], "semantic": vector is not None}


def inspect(issue: UUID, name: str, params: dict[str, Any]) -> dict[str, Any]:
    files = snapshot()
    ws = Workspace(
        id=uuid4(), created_at=datetime.now(UTC), issue_id=issue, baseline=files, files=files
    )
    op = name.removeprefix("repo_")
    if op == "metadata":
        return {"digest": ws.metadata()["baseline_digest"], "count": len(files)}
    return ws.inspect(op, params.get("path", params.get("term", "")), params.get("offset", 0))


async def crm(name: str, args: BaseModel) -> dict[str, Any]:
    # The API wheel can run independently of the optional CollectCRM checkout.
    try:
        from sample_crm import diagnose
        from sample_crm.collection_crm.analytics import Window
        from sample_crm.collection_crm.config import Diagnostic
    except ImportError:
        raise Failure(503, "crm_offline") from None
    if isinstance(args, ReportFilters):
        try:
            args = Window.model_validate(args.model_dump(exclude_none=True))
        except ValidationError:
            raise Failure(422, "invalid_arguments") from None
    params = args.model_dump(mode="json", exclude_none=True)
    try:
        if name == "audit":
            result = await diagnose.audit(Diagnostic(), Window.model_validate(params))
            check(name, result, params)
            return dict(scope=params, data=result)
        response = await diagnose.request(name, params)
        status = response["status"]
        if status in (401, 403):
            raise Failure(403, "crm_denied")
        if status != 200:
            raise Failure(
                503 if status >= 500 or status in (408, 429) else 422, "crm_http_" + str(status)
            )
        if not response.get("request_id") or not isinstance(response.get("data"), (dict, list)):
            raise Failure(502, "invalid_response")
        UUID(response["request_id"])
        check(name, response["data"], params)
        return dict(scope=params, **response)
    except httpx.TimeoutException:
        raise TimeoutError from None
    except (OSError, SQLAlchemyError, httpx.HTTPError, ValidationError, ValueError):
        raise Failure(503, "database_unavailable" if name == "audit" else "crm_offline") from None


async def dispatch(c: Scope, t: Tool, args: BaseModel) -> dict[str, Any]:
    u, m, op = c.unit, c.memory, t.operation
    if op == "flow":
        from resolveos.flow.views import progress

        return await progress(u)
    if t.capability == "product":
        from resolveos.product.operations import perform as product_action

        return await product_action(c, args)
    if t.capability == "repair":
        from resolveos.engineering.operations import perform

        try:
            return await perform(c, t.name, args)
        except (OSError, ValueError):
            raise Failure(422, "invalid_source_or_edit") from None
    if op == "crm":
        return await crm(t.name, args)
    if op == "repo":
        if os.getenv("RESOLVEOS_ENGINEERING_ORG"):
            from resolveos.engineering.registry import approved

            approved(u)
        try:
            return await asyncio.to_thread(inspect, u.issue, t.name, args.model_dump())
        except (OSError, ValueError):
            raise Failure(503, "repository_unavailable") from None
    if op == "classifications":
        return {"history": c.history}
    if op == "issue":
        issue = await fetch(u.db, u.access, u.issue)
        report = (await m.search(Query(mode="timeline", source="message", limit=1))).hits[0]
        return dict(
            id=u.issue,
            status=issue.status,
            classification=issue.classification,
            report=report.body,
            message=report.id,
        )
    if op == "messages":
        result = await m.search(Query(mode="recent", source="message", limit=8))
        return {"messages": [dict(id=h.id, body=h.body, actor=h.actor) for h in result.hits]}
    if isinstance(args, Search):
        if op == "duplicates":
            return await duplicates(c, args)
        mode = route(args.query) if args.mode == "auto" else args.mode
        q = Query(
            query=args.query,
            tier="archive" if op == "archive" else "recall",
            policy=args.policy,
            mode=mode,
            limit=3,
            visibility="organization" if op == "archive" and "memory" not in c.allowed() else None,
        )
        found = await m.search(q)
        if (
            found.quality in ("insufficient", "ambiguous")
            and args.mode == "auto"
            and not found.corrected
        ):
            found = await m.search(
                q.model_copy(update={"mode": "hybrid" if mode != "hybrid" else "lexical"})
            )
        hits = [h.model_dump(mode="json") for h in found.hits]
        if op == "archive" and not args.policy and "memory" in c.allowed():
            from resolveos.flow.history import lookup

            for item in await lookup(u, m, q):
                hits.append(
                    item.model_dump(mode="json") | {"historical_source": str(item.issue_id)}
                )
        return dict(
            mode=found.request.mode,
            requested=mode,
            corrected=found.corrected or found.request.mode != mode,
            quality=found.quality,
            semantic=found.semantic,
            error=found.error,
            hits=hits,
        )
    if isinstance(args, Note):
        return (
            await m.core.propose(
                Proposal(kind=Kind(args.kind), body=args.body, evidence_id=args.evidence_id)
            )
        ).model_dump(mode="json")
    if isinstance(args, Reject):
        await m.evidence.get(args.evidence_id)
        return (await m.core.reject(args.ref, args.reason)).model_dump(mode="json") | {
            "support": str(args.evidence_id)
        }
    if isinstance(args, Ref):
        if op == "evidence":
            return (await m.evidence.get(args.ref)).model_dump(mode="json")
        return (await m.page((args.ref,)))[0].model_dump(mode="json")
    core = await m.core.read()
    if op == "core":
        return core.model_dump(mode="json")
    if op == "conflicts":
        return {"conflicts": [x.model_dump(mode="json") for x in core.conflicts]}
    if op == "rejected":
        return {
            "rejected": [
                x.model_dump(mode="json") for x in core.records if x.state == State.REJECTED
            ]
        }
    if op == "questions":
        return {
            "questions": [
                {
                    "id": r.id,
                    "question": r.body,
                    "answer": (await m.evidence.get(r.answer_id)).body if r.answer_id else None,
                }
                for r in [x for x in core.records if x.kind == Kind.QUESTION][-10:]
            ]
        }
    raise Failure(403, "permission_denied")
