"""Durable scheduling with a synchronous Psycopg graph in a worker thread.

Async domain services stay on the engine's owning event loop, including on
Windows where psycopg async connections cannot use a Proactor loop.
"""

import asyncio
import sqlite3
from collections.abc import Coroutine
from typing import Any, TypedDict
from uuid import UUID

import psycopg
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context
from psycopg.rows import dict_row
from sqlalchemy.engine import make_url

from resolveos.core.errors import Failure
from resolveos.engineering.contracts import Objective
from resolveos.memory.manager import MemoryManager
from resolveos.memory.store import Store
from resolveos.persistence.issues import fetch

from .contracts import ACTIVE, Limits
from .executor import Executor
from .gateway import Config, OpenAI, Provider
from .groq import GroqFree
from .intake import Plan as IntakePlan
from .intake import stamp
from .models import Payload
from .orchestration import MultiModel
from .quota import Blocked, Ledger
from .routing import PROFILE
from .service import actions, event, get_run, now, pending


class Cursor(TypedDict):
    step: int
    route: str
    pending: str


class Runtime(Executor):
    def __init__(
        self, store: Store, url: str, config: Config, *, provider: Provider | None = None
    ) -> None:
        super().__init__(store)
        self.config = config
        self.provider = provider or (
            MultiModel(config, store.organization_id, self.authorize_dispatch, store=store)
            if config.provider == "groq_free"
            else OpenAI(config)
        )
        self.url = url

    def configured(self) -> None:
        if isinstance(self.provider, GroqFree):
            raise Failure(403, "smoke_only")
        if self.config.provider == "groq_free":
            self.config.require_groq(self.store.organization_id)
            if (
                type(self.provider) is not MultiModel
                or self.provider.config is not self.config
                or self.provider.authorize != self.authorize_dispatch
            ):
                raise Failure(403, "provider_mismatch")
        elif self.config.provider == "openai" and (
            type(self.provider) is not OpenAI or self.provider.config is not self.config
        ):
            raise Failure(403, "provider_mismatch")
        elif self.config.model == PROFILE:
            raise Failure(403, "provider_mismatch")
        if isinstance(self.provider, OpenAI):
            self.config.require(self.store.organization_id)

    async def authorize_dispatch(self, rid: UUID, correlation: UUID) -> None:
        """Recheck access and cancellation between scans, retries and reviews."""
        async with self.store.transaction("authorize_dispatch") as u:
            run = await get_run(u, rid)
            if scope := self.config.options.amendment:
                from resolveos.flow.core import required

                if (
                    scope.organization != u.org
                    or scope.issue != u.issue
                    or scope.owner != u.actor
                    or run.actor_id != u.actor
                    or (await required(u)).owner != u.actor
                    or "product" not in run.capabilities
                    or "repair" in run.capabilities
                ):
                    raise Failure(403, "amendment_scope_changed")
            if self.config.options.decision_scope or self.config.options.repair_link:
                window = self.config.options.decision_scope or self.config.options.repair_link
                assert window is not None
                from resolveos.flow.contracts import Settings
                from resolveos.flow.core import required

                from .intake import permitted, stamp

                permitted(self.config, Settings(), u.org, u.issue)
                link = await stamp(u, rid)
                current = await required(u)
                if (
                    not link
                    or link.cycle != current.cycle
                    or current.owner != u.actor
                    or (
                        self.config.options.decision_scope and not link.detail.get("decision_retry")
                    )
                    or (
                        self.config.options.repair_link
                        and (
                            link.detail.get("stage") != "engineering"
                            or "repair" not in run.capabilities
                        )
                    )
                    or link.detail.get("campaign") != self.config.options.campaign
                    or link.detail.get("retry_of")
                    != str(
                        self.config.options.repair_link.predecessor
                        if self.config.options.repair_link
                        else window.interrupted
                    )
                ):
                    raise Failure(403, "decision_authorization")
            if "repair" in run.capabilities:
                from resolveos.engineering.registry import approved, investigation

                approved(u, (await investigation(u, rid)).baseline)
            if run.status != "RUNNING" or now() >= run.deadline or run.model != PROFILE:
                raise Failure(403, "inactive")
            action = next((a for a in await actions(u, run) if a.id == correlation), None)
            issue = await fetch(u.db, u.access, u.issue)
            if (
                not action
                or action.status != "RESERVED"
                or action.source_version != issue.version
                or action.memory_version != await u.version()
            ):
                raise Failure(403, "stale_context")

    async def repair_capacity(self, run: UUID | None = None) -> None:
        try:
            await asyncio.to_thread(
                Ledger(self.config.options).preflight, starting=run is None, run=run
            )
        except Blocked as exc:
            raise Failure(429, exc.code) from None
        except (OSError, sqlite3.Error):
            raise Failure(503, "accounting_unavailable") from None

    async def start(
        self,
        *,
        limits: Limits | None = None,
        delegated: set[str] | None = None,
        engineering: Objective | None = None,
        product: bool = False,
        dispatch: IntakePlan | None = None,
    ) -> UUID:
        self.configured()
        if self.config.options.amendment and (
            not product or engineering or self.config.provider != "groq_free"
        ):
            raise Failure(403, "product_run_required")
        if (
            (engineering or product)
            and self.config.provider == "groq_free"
            and not self.config.options.campaign
        ):
            raise Failure(403, "campaign_required")
        if (
            (engineering or product)
            and self.config.provider != "groq_free"
            and (self.config.provider != "disabled" or isinstance(self.provider, OpenAI))
        ):
            raise Failure(
                403, "unsupported_product_profile" if product else "unsupported_repair_profile"
            )
        if (linked := self.config.options.repair_link) and (
            not dispatch
            or dispatch.retry_of != linked.predecessor
            or not engineering
            or product
            or self.config.provider != "groq_free"
        ):
            raise Failure(403, "repair_link_required")
        if self.config.options.decision_scope and (
            not dispatch or not dispatch.decision_retry or product or engineering
        ):
            raise Failure(403, "decision_authorization")
        if self.config.provider == "groq_free" and limits:
            cap = self.config.limits()
            limits = limits.model_copy(
                update=dict(
                    usd=cap.usd,
                    calls=min(cap.calls, limits.calls),
                    retries=min(cap.retries, limits.retries),
                    tools=min(cap.tools, limits.tools),
                    seconds=min(cap.seconds, limits.seconds),
                )
            )
        if engineering and self.config.provider == "groq_free":
            from resolveos.engineering.registry import approved

            async with self.store.transaction("repair_preflight") as u:
                approved(u)
            if limits and (limits.calls < 10 or limits.tools < 8):
                raise Failure(429, "repair_budget")
            await self.repair_capacity()
        from resolveos.flow.contracts import Settings
        from resolveos.ops.generation import generation

        return await self.create(
            self.config.model,
            limits or self.config.limits(),
            delegated,
            generation=generation(self.config, Settings()) if dispatch else None,
            engineering=engineering,
            product=product,
            dispatch=dispatch,
            campaign=self.config.options.campaign if self.config.provider == "groq_free" else None,
        )

    async def state(self, rid: UUID, step: int) -> Cursor:
        async with self.store.transaction("graph_state") as u:
            r = await get_run(u, rid)
            p = await pending(u, r)
            return Cursor(
                step=step,
                route="stop" if r.status not in ACTIVE else "wait" if p else "next",
                pending=str(p.id) if p else "",
            )

    async def prepare(self, rid: UUID) -> int | None:
        async with self.store.transaction("graph_resume", write=True) as u:
            from resolveos.flow.core import STOP

            if (await fetch(u.db, u.access, u.issue)).status in STOP:
                raise Failure(409, "inactive_issue")
            r = await get_run(u, rid)
            if r.status not in ("CREATED", "RUNNING"):
                raise Failure(409, "not_runnable")
            if r.model != self.config.model:
                raise Failure(409, "model_changed")
            if (
                "product" in r.capabilities
                and r.model == PROFILE
                and not self.config.options.campaign
            ):
                raise Failure(403, "campaign_required")
            if "repair" in r.capabilities and r.model == PROFILE:
                from resolveos.engineering.registry import approved, investigation

                approved(u, (await investigation(u, rid)).baseline)
                if not self.config.options.campaign:
                    raise Failure(403, "campaign_required")
                await self.repair_capacity(rid)
            wait = r.conclusion.get("capacity_wait")
            index = "memory" in r.capabilities and not wait
            await event(u, r, "RUN_RESUMED")
        if index:
            report = await MemoryManager(self.store).index()
            async with self.store.transaction("index_report", write=True) as u:
                r = await get_run(u, rid)
                if r.status in ACTIVE:
                    await event(u, r, "INDEX_BATCH", **report.model_dump())
        return int(wait["step"]) if wait else None

    async def save_cursor(self, rid: UUID, checkpoint: str) -> None:
        async with self.store.transaction("save_cursor", write=True) as u:
            r = await get_run(u, rid)
            if not r.checkpoint or r.checkpoint < checkpoint:
                r.checkpoint = checkpoint

    def drive(self, rid: UUID, thread: UUID, loop: asyncio.AbstractEventLoop) -> str:
        def sync[T](coro: Coroutine[Any, Any, T]) -> T:
            return asyncio.run_coroutine_threadsafe(coro, loop).result()

        def decide(state: Cursor) -> dict[str, str]:
            if sync(self.decide(rid, state["step"])):
                raise Failure(409, "capacity_wait")
            return {"route": "execute"}

        def execute(state: Cursor) -> Cursor:
            sync(self.execute(rid, state["step"]))
            return sync(self.state(rid, state["step"]))

        def wait(state: Cursor) -> dict[str, str]:
            interrupt({"interrupt": state["pending"]})
            return {"pending": ""}

        def advance(state: Cursor) -> dict[str, int]:
            return {"step": state["step"] + 1}

        graph = StateGraph(Cursor)
        graph.add_node("decide", decide)
        graph.add_node("execute", execute)
        graph.add_node("wait", wait)
        graph.add_node("advance", advance)
        graph.add_edge(START, "decide")
        graph.add_edge("decide", "execute")
        graph.add_conditional_edges(
            "execute", lambda s: s["route"], {"stop": END, "wait": "wait", "next": "advance"}
        )
        graph.add_edge("wait", "advance")
        graph.add_edge("advance", "decide")
        config: RunnableConfig = {
            "configurable": {"thread_id": str(thread)},
            "recursion_limit": 110,
        }
        dsn = make_url(self.url).set(drivername="postgresql").render_as_string(hide_password=False)
        with (
            tracing_context(enabled=False),
            psycopg.connect(
                dsn,
                autocommit=True,
                row_factory=dict_row,
                connect_timeout=5,
                prepare_threshold=0,
                options="-c search_path=resolve_graph -c statement_timeout=15000 -c timezone=0",
            ) as conn,
        ):
            row = conn.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s,0)) as locked", (str(rid),)
            ).fetchone()
            if not row or not row["locked"]:
                raise Failure(409, "worker_busy")
            waiting_step = sync(self.prepare(rid))
            app = graph.compile(checkpointer=PostgresSaver(conn))
            snapshot = app.get_state(config)
            if waiting_step is not None and (
                snapshot.next != ("decide",)
                or snapshot.interrupts
                or snapshot.values.get("step") != waiting_step
            ):
                # A missing or unrelated graph checkpoint cannot restart an investigation.
                raise Failure(409, "stale_capacity_checkpoint")
            initial: Any = None
            if snapshot.interrupts:
                initial = Command(resume=True)
            elif not snapshot.values and not snapshot.next:
                initial = Cursor(step=1, route="next", pending="")
            elif not snapshot.next:
                raise Failure(409, "checkpoint_terminal")
            try:
                app.invoke(initial, config, durability="sync")
                snapshot = app.get_state(config)
                # Recovery if an answer committed before the interrupt checkpoint.
                if snapshot.interrupts and sync(self.state(rid, 0))["route"] == "next":
                    app.invoke(Command(resume=True), config, durability="sync")
                    snapshot = app.get_state(config)
            except Failure as exc:
                if exc.code == "capacity_wait":
                    # LangGraph has committed the cursor even though invoke raised.
                    # Keep the original wait and charge journal intact.
                    snapshot = app.get_state(config)
                    if snapshot.next == ("decide",) and snapshot.config:
                        cursor = snapshot.config.get("configurable", {}).get("checkpoint_id")
                        if cursor:
                            sync(self.save_cursor(rid, str(cursor)))
                raise
            return str(snapshot.config.get("configurable", {}).get("checkpoint_id", ""))

    async def resume(self, rid: UUID) -> Payload:
        self.configured()
        async with self.store.transaction("authorize_resume") as u:
            thread = (await get_run(u, rid)).thread
            if "flow_job" not in u.metrics and await stamp(u, rid):
                raise Failure(403, "worker_required")
        try:
            checkpoint = await asyncio.to_thread(
                self.drive, rid, thread, asyncio.get_running_loop()
            )
        except psycopg.Error:
            raise Failure(503, "checkpoint_unavailable") from None
        await self.save_cursor(rid, checkpoint)
        return await self.inspect(rid)
