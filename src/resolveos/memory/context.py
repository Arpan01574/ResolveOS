"""Budget the serialized data blocks. Instructions remain outside untrusted memory."""

import asyncio
import time
from typing import Literal, Protocol
from uuid import UUID

from pydantic import Field, model_validator
from sqlalchemy import text

from resolveos.core.errors import Failure

from .contracts import Data, Kind, State, safe
from .core import snapshot
from .embeddings import Provider
from .retrieval import Ranking, search
from .sources import Hit, Query, corpus, hit, timeline
from .store import Unit


class Counter(Protocol):
    name: str

    def count(self, value: str) -> int: ...


class Bytes:
    name = "utf8_upper_estimate"

    def count(self, value: str) -> int:
        return len(value.encode())


class Window(Data):
    query: str = Field(min_length=1, max_length=500)
    capacity: int = Field(16000, gt=0, le=1000000)
    output: int = Field(2000, ge=0)
    system: int = Field(1000, ge=0)
    tools: int = Field(1500, ge=0)
    framing: int = Field(100, ge=0)
    safety: int = Field(500, gt=0)
    requested: tuple[UUID, ...] = Field((), max_length=12)
    exclude: tuple[UUID, ...] = Field((), max_length=50)
    recent: int = Field(12, ge=1, le=50)
    hits: int = Field(8, ge=1, le=25)
    focus: Literal["engineering", "product"] = "engineering"
    elevated: float = Field(0.7, gt=0, lt=1)
    high: float = Field(0.85, gt=0, le=1)

    @property
    def budget(self) -> int:
        return self.capacity - self.output - self.system - self.tools - self.framing - self.safety

    @model_validator(mode="after")
    def check(self) -> "Window":
        if self.budget <= 0 or self.elevated >= self.high:
            raise ValueError("invalid context budget")
        safe(self.query)
        return self


class Block(Data):
    tier: str
    ref: UUID
    label: str
    content: str
    sources: tuple[UUID, ...] = ()
    mandatory: bool = False
    priority: int = 0
    truncated: bool = False
    trusted: Literal[False] = False


class Evicted(Data):
    ref: UUID
    tier: str
    reason: str
    saved: int
    sources: tuple[UUID, ...]


class Context(Data):
    blocks: list[Block]
    evicted: list[Evicted]
    budget: int
    before: int
    after: int
    mandatory: int
    optional: int
    reserved_output: int
    counter: str
    overflow: bool
    pressure_before: str
    pressure: str
    compacted: bool
    compaction_ms: float
    retrieval: str
    revision: int


def pressure(value: int, w: Window) -> str:
    if value > w.budget:
        return "overflow"
    if value >= w.high * w.budget:
        return "high"
    if value >= w.elevated * w.budget:
        return "elevated"
    return "normal"


def compact(
    blocks: list[Block], w: Window, counter: Counter, quality: str, revision: int
) -> Context:
    start = time.perf_counter()
    ordered = sorted(blocks, key=lambda b: (not b.mandatory, -b.priority))
    costs = [counter.count(b.model_dump_json()) + counter.count("\n") for b in ordered]
    if any(c <= 0 for c in costs):
        raise Failure(422, "invalid_counter")
    mandatory = sum(cost for cost, b in zip(costs, ordered, strict=True) if b.mandatory)
    before = sum(costs)
    overflow = mandatory > w.budget
    selected: list[Block] = []
    evicted: list[Evicted] = []
    used = 0
    seen: set[UUID] = set()
    for b, cost in zip(ordered, costs, strict=True):
        reason = ""
        if overflow:
            reason = "mandatory_overflow"
        elif not b.mandatory:
            if b.ref in seen:
                reason = "duplicate"
            elif b.ref in w.exclude:
                reason = "page_out"
            elif used + cost > w.budget:
                reason = "budget"
        if reason:
            evicted.append(
                Evicted(ref=b.ref, tier=b.tier, reason=reason, saved=cost, sources=b.sources)
            )
        else:
            selected.append(b)
            seen.add(b.ref)
            used += cost
    return Context(
        blocks=selected,
        evicted=evicted,
        budget=w.budget,
        before=before,
        after=used,
        mandatory=mandatory,
        optional=max(0, used - mandatory),
        reserved_output=w.output,
        counter=counter.name,
        overflow=overflow,
        pressure_before=pressure(before, w),
        pressure=pressure(mandatory if overflow else used, w),
        compacted=bool(evicted) and not overflow,
        compaction_ms=(time.perf_counter() - start) * 1000,
        retrieval=quality,
        revision=revision,
    )


def external(h: Hit, priority: int, mandatory: bool = False) -> Block:
    return Block(
        tier="archive" if h.source == "chunk" else "recall",
        ref=h.id,
        label=f"{h.source}/{h.category}/{h.state} {h.reference} v{h.version} active={h.active} {h.heading}",
        content=h.body,
        sources=(h.parent,) if h.parent else (),
        mandatory=mandatory,
        priority=priority,
        truncated=h.truncated,
    )


async def page_in(u: Unit, refs: tuple[UUID, ...]) -> list[Hit]:
    if len(refs) > 12:
        raise Failure(422, "page_limit")
    if not refs:
        return []
    sql, p = corpus(u, Query(mode="timeline", history=True))
    rows = await u.db.execute(
        text(sql + "SELECT * FROM corpus WHERE id=ANY(CAST(:refs AS uuid[])) LIMIT 13"),
        {**p, "refs": list(refs)},
    )
    found = {r["id"]: hit(r, 1200) for r in rows.mappings()}
    if set(refs) != found.keys():
        raise Failure(404, "not_found")
    return [found[r] for r in refs]


async def assemble(
    u: Unit, w: Window, provider: Provider, ranking: Ranking, counter: Counter
) -> Context:
    core = await snapshot(u)
    if not core.version:
        raise Failure(409, "initialize_first")
    blocks = [
        Block(
            tier="input",
            ref=u.issue,
            label=f"issue {u.issue}",
            content=w.query,
            mandatory=True,
            priority=200,
        )
    ]
    disputed: set[UUID] = set()
    for c in core.conflicts:
        disputed.update((c.left_id, c.right_id))
        blocks.append(
            Block(
                tier="core",
                ref=c.id,
                label="unresolved conflict",
                content=c.reason,
                sources=(c.left_id, c.right_id),
                mandatory=True,
                priority=150,
            )
        )
    for r in core.records:
        required = bool(
            r.pin
            or r.id in disputed
            or r.kind in {Kind.CONSTRAINT, Kind.OBJECTIVE, Kind.DECISION}
            or (r.kind == Kind.QUESTION and not r.answer_id)
            or r.state == State.VERIFIED
        )
        priority = 85 if r.answer_id or r.kind in (Kind.ATTEMPT, Kind.REFLECTION) else 50
        blocks.append(
            Block(
                tier="core",
                ref=r.id,
                label=f"{r.kind}/{r.state} actor={r.actor_id} pin={r.pin}",
                content=r.body,
                mandatory=required,
                priority=120 if required else priority,
                sources=tuple(x for x in (r.evidence_id, r.answer_id) if x),
            )
        )
    blocks.extend(external(h, 110) for h in await page_in(u, w.requested))
    recent = await timeline(
        u, Query(mode="recent", source="message", tier="recall", limit=w.recent)
    )
    blocks.extend(external(h, 70 - i) for i, h in enumerate(recent))
    ranked = await search(u, Query(query=w.query, limit=w.hits), provider, ranking)
    for i, h in enumerate(ranked.hits):
        prefer = h.source in (
            ("evidence", "record") if w.focus == "engineering" else ("chunk", "message")
        )
        priority = 100 if h.state == "approved" else 90 if prefer else 80
        blocks.append(external(h, priority - i))
    context = await asyncio.to_thread(compact, blocks, w, counter, ranked.quality, core.version)
    u.metrics.update(
        before=context.before,
        after=context.after,
        pressure=context.pressure,
        evicted=len(context.evicted),
        overflow=context.overflow,
        compaction_ms=context.compaction_ms,
        revision=core.version,
    )
    return context
