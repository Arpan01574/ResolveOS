"""Assemble minimal untrusted inputs and reserve each model attempt durably."""

import asyncio
import json
from time import perf_counter
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.memory.context import Window
from resolveos.memory.contracts import digest, safe
from resolveos.memory.sources import Query
from resolveos.persistence.issues import fetch

from .contracts import ACTIVE, Limits, Spend
from .gateway import Config, Provider, Reply, Request, compact_schema, invoke, validate
from .models import Action, Interrupt, Progress, Run
from .prompt import VERSION
from .routing import Resolution, Task
from .service import Lifecycle, actions, bound, end, event, get_run, now, total
from .tools import Scope


async def build(c: Scope, r: Run, rows: list[Action], cfg: Config, aid: UUID) -> Request:
    latest = (await c.memory.search(Query(mode="recent", source="message", limit=3))).hits
    compressed = any(a.observation.get("error") == "context_length" for a in rows)
    messages = [dict(id=str(h.id), body=h.body, actor=str(h.actor)) for h in latest]
    u = c.unit
    # Include only the answered clarification attached to the rechecked evidence.
    prior_runs = {a.run_id for a in rows if a.run_id != r.id}
    responses = list(
        await u.db.scalars(
            select(Interrupt)
            .where(
                Interrupt.organization_id == u.org,
                Interrupt.issue_id == u.issue,
                (Interrupt.run_id == r.id)
                | (
                    Interrupt.run_id.in_(prior_runs)
                    & (Interrupt.actor_id == u.actor)
                    & (Interrupt.category == "CLARIFICATION")
                    & (Interrupt.status == "ANSWER")
                ),
            )
            .order_by(Interrupt.created_at.desc())
            .limit(8)
        )
    )
    replies = await u.db.scalars(
        select(Progress.detail).where(
            Progress.organization_id == u.org,
            Progress.issue_id == u.issue,
            Progress.run_id == r.id,
            Progress.kind == "HUMAN_RESPONSE",
        )
    )
    reviews = {e["interrupt"]: e.get("review") for e in replies if e.get("review")}
    linked = {str(i.reply_id) for i in responses if i.reply_id}
    answers = {m["id"]: m["body"] for m in messages if m["id"] in linked}
    inputs: dict[str, Any] = dict(
        objective=r.objective,
        messages=messages,
        plan=r.plan,
        classification=r.disposition,
        human=[
            dict(
                key=i.key,
                question=i.prompt,
                status=i.status,
                message_id=str(i.reply_id) if i.reply_id else None,
                response=answers.get(str(i.reply_id)) if i.reply_id else reviews.get(str(i.id)),
            )
            for i in responses
        ],
        budget=dict(used=r.spend, limits=r.limits),
        recent=[
            dict(
                id=str(a.id),
                decision=a.decision,
                status=a.status,
                observation=a.observation
                if a in rows[-3:]
                else {"error": a.observation.get("error")},
            )
            for a in rows[-8:]
        ],
    )
    if prior_runs:
        # Rechecked observations must remain visible during both classification and
        # handoff. Avoid retransmitting the exact classification as a second observation.
        for row, item in zip(rows[-8:], inputs["recent"], strict=True):
            if row.run_id in prior_runs or str(row.id) in r.disposition.get("evidence", []):
                item["observation"] = row.observation
            if r.disposition and row.observation.get("data") == r.disposition:
                item["observation"] = {"same_as": "classification"}
        inputs["rechecked"] = [str(a.id) for a in rows if a.run_id in prior_runs]
    if "product" in r.capabilities:
        from resolveos.product.repository import latest as latest_prd
        from resolveos.product.views import status as product_status

        if "product" not in c.allowed():
            raise Failure(403, "forbidden")
        inputs["product"] = await product_status(u, await latest_prd(u))
        for prior in inputs["recent"]:
            decision = prior.get("decision") or {}
            action = decision.get("action", {})
            if action.get("tool") in ("product_edit", "ticket_plan"):
                prior["decision"] = decision | {
                    "action": action | {"arguments": "[see stored product revision or plan]"}
                }
    if "repair" in r.capabilities:
        if "repair" not in c.allowed():
            raise Failure(403, "repository_not_delegated")
        from resolveos.engineering.models import Verification
        from resolveos.engineering.registry import approved, entries, investigation
        from resolveos.engineering.review import evidence

        i = await investigation(u, r.id)
        approved(u, i.baseline)
        inputs["engineering"] = dict(objective=i.objective, baseline=i.baseline)
        if cfg.options.protect_repair:
            from .intake import stamp

            link = await stamp(u, r.id)
            if link and link.detail.get("stage") == "engineering" and link.detail.get("prior"):
                origin = await get_run(u, UUID(link.detail["prior"]))
                if (
                    origin.status != "HANDOFF_REQUIRED"
                    or not origin.disposition.get("committed")
                    or origin.conclusion.get("destination") != "engineering"
                ):
                    raise Failure(409, "stale_handoff")
                # Prior findings inform the specialist. Prior action IDs are never
                # made citable in the engineering journal.
                inputs["engineering"]["intake"] = {
                    k: origin.disposition[k]
                    for k in ("label", "reason", "comparison")
                    if k in origin.disposition
                }
        proofs = await entries(u, i, Verification)
        if proofs and proofs[-1].status == "PASSED":
            _, _, inputs["review_packet"] = await evidence(u, r, i)
    for entry in inputs["recent"]:
        observation = entry["observation"]
        if "evidence_id" in observation:
            # Memory lookup IDs are distinct from action citations. Never alter the journal.
            copy = observation.copy()
            copy["memory_proof_id"] = copy.pop("evidence_id")
            entry["observation"] = copy

    # Keep the schema constraints and emit one copy per argument type.
    tools = c.discover()
    schemas = {}
    for entry in tools:
        schema = entry["parameters"]
        name = schema["title"]
        if entry["name"] in ("product_edit", "ticket_plan"):
            schema = {
                "type": "object",
                "required": schema["required"],
                "properties": {
                    k: (
                        {
                            "type": "object",
                            "description": "Use product_inspect schema for nested fields",
                        }
                        if k in ("sections", "tickets")
                        else {
                            "type": "array",
                            "description": "Use product_inspect schema key positions or pairs of position UUIDs",
                        }
                        if k in ("positions", "possible_conflicts")
                        else {"type": "string", "pattern": "^[a-f0-9]{64}$"}
                        if k == "digest"
                        else {"type": "integer", "minimum": 1, "maximum": 100}
                        if k == "number"
                        else v
                    )
                    for k, v in schema["properties"].items()
                },
            }
        schemas[name] = compact_schema(schema)
        entry["parameters"] = name
    seen: dict[str, str] = {r.objective: "objective"}
    if prior_runs:
        for received in inputs["human"]:
            if received["question"]:
                seen[received["question"]] = "human.question"
    for msg in messages:
        if msg["id"] in answers:
            seen[msg.pop("body")] = msg["id"]
            msg["same_as"] = "human.response"
        elif msg["body"] in seen:
            msg["same_as"] = seen[msg.pop("body")]
        else:
            seen[msg["body"]] = msg["id"]

    def request(blocks: list[object]) -> Request:
        data = dict(tools=tools, schemas=schemas, untrusted=inputs, memory=blocks)
        if "engineering" in inputs and cfg.provider == "groq_free":
            from resolveos.engineering.intelligence import engineering_input

            data = engineering_input(data)
        body = json.dumps(
            data,
            ensure_ascii=False,
            default=str,
            separators=(",", ":"),
        )
        return Request(
            correlation=aid,
            model=r.model,
            inputs=safe(body),
            output=cfg.max_output_tokens,
            timeout=cfg.timeout_seconds,
            citations=tuple(
                a.id
                for a in rows[-8:]
                if a.status == "SUCCEEDED"
                and a.finished
                and a.decision
                and a.decision["action"]["kind"] == "CALL_TOOL"
            ),
        )

    capacity = cfg.context_window // 2 if compressed else cfg.context_window
    if request([]).estimate + cfg.max_output_tokens > capacity:
        if len(inputs["recent"]) > 2:
            # Do not drop the successful citation history behind the model's back.
            raise Failure(422, "context_overflow")
    room = capacity - request([]).estimate - cfg.max_output_tokens - 256
    if room <= 0:
        raise Failure(422, "context_overflow")
    if "memory" not in c.allowed():
        return request([])
    context = await c.memory.context(
        Window(
            query=latest[0].body[:500],
            capacity=min(32000, room) + 100,
            safety=100,
            system=0,
            framing=0,
            output=0,
            tools=0,
            recent=4,
            hits=4,
        )
    )
    if context.overflow:
        raise Failure(422, "context_overflow")
    blocks: list[object] = []
    for block in context.blocks:
        item = block.model_dump(mode="json", exclude={"priority"})
        if block.content in seen:
            item.pop("content")
            item["same_as"] = seen[block.content]
        else:
            seen[block.content] = str(block.ref)
        blocks.append(item)
    return request(blocks)


class Planner(Lifecycle):
    config: Config
    provider: Provider

    async def decide(self, rid: UUID, step: int) -> None:
        async with self.store.transaction("decision_reserve", write=True) as u:
            r = await get_run(u, rid)
            if r.status not in ("CREATED", "RUNNING"):
                return
            rows = await actions(u, r)
            prior = next((a for a in rows if a.step == step), None)
            if prior:
                if prior.status == "RESERVED":
                    prior.finished = now()
                    prior.status = "UNKNOWN_OUTCOME"
                    await end(u, r, "ESCALATED", "interrupted_model_call")
                return
            if step != len(rows) + 1:
                raise Failure(409, "journal_gap")
            limits = Limits.model_validate(r.limits)
            used = Spend.model_validate(r.spend)
            issue_calls = (await total(u))["calls"]
            if used.calls >= limits.calls or issue_calls >= 100 or now() >= r.deadline:
                await end(u, r, "BUDGET_EXHAUSTED", "call_or_time_limit")
                return
            if used.stalled >= 3:
                await end(u, r, "ESCALATED", "no_progress")
                return
            r.status = "RUNNING"
            scope = await bound(u, r, self.config.crm_organization)
            aid = uuid4()
            u.metrics.update(run=str(rid), action=str(aid), step=step)
            started = perf_counter()
            try:
                from .recovery import rechecked

                fresh = await rechecked(u, r, scope, self.config, first=step == 1)
                # Revalidation can spend tools before the first model reservation.
                used = Spend.model_validate(r.spend)
                req = await build(scope, r, fresh + rows, self.config, aid)
                if self.config.provider == "groq_free":
                    previous_retries = sum(
                        1
                        for row in rows
                        for inv in row.usage.get("invocations", [])
                        if inv["attempt"]
                    )
                    req = req.model_copy(
                        update={
                            "resolution": Resolution(
                                id=rid,
                                engineering="repair" in r.capabilities,
                                visibility=digest(
                                    json.dumps(
                                        [
                                            str(u.org),
                                            str(u.issue),
                                            str(u.actor),
                                            u.access.role,
                                            sorted(scope.allowed()),
                                            str(self.config.crm_organization),
                                        ]
                                    )
                                ),
                                calls=min(limits.calls, 100 - issue_calls + used.calls),
                                inputs=limits.input_tokens,
                                outputs=limits.output_tokens,
                                retries=limits.retries,
                                extra_inputs=limits.input_tokens - used.input_tokens - req.estimate,
                                extra_outputs=limits.output_tokens
                                - used.output_tokens
                                - req.output,
                                external_retries=max(0, used.retries - previous_retries),
                            )
                        }
                    )
            except Failure as exc:
                await end(u, r, "ESCALATED", exc.code)
                return
            cost = self.config.price(req.estimate, req.output)
            reservation = used.reserve(limits, req.estimate, req.output, cost)
            if (
                not reservation
                or req.estimate + req.output > self.config.context_window
                or (
                    self.config.max_cost_per_run_usd
                    and (reservation.reserved_usd or 0) > self.config.max_cost_per_run_usd
                )
            ):
                await end(u, r, "BUDGET_EXHAUSTED", "context_token_or_cost_limit")
                return
            issue = await fetch(u.db, u.access, u.issue)
            r.spend = reservation.model_dump(mode="json")
            usage = dict(
                prompt="resolveproduct-1"
                if "product" in r.capabilities
                else "resolveengine-1"
                if "repair" in r.capabilities
                else VERSION,
                model=r.model,
                provider=self.config.provider,
                revision=await u.version(),
                issue_version=issue.version,
                counting=self.provider.capabilities.counter,
                context_ms=round(1000 * (perf_counter() - started), 2),
                estimate=req.estimate,
                reserved_output=req.output,
                reserved_cost=str(cost) if cost is not None else None,
            )
            await u.insert(
                Action(
                    **u.keys,
                    id=aid,
                    run_id=rid,
                    step=step,
                    status="RESERVED",
                    usage=usage,
                    source_version=issue.version,
                    memory_version=await u.version(),
                )
            )
            await event(u, r, "MODEL_RESERVED", action=str(aid), step=step, **usage)
            seconds = (r.deadline - now()).total_seconds()
            if self.config.provider == "groq_free":
                req = req.model_copy(update={"timeout": min(req.timeout, max(0, int(seconds)))})
        # No issue lock or SQL transaction during remote inference.
        start = perf_counter()
        try:
            async with asyncio.timeout(max(0, seconds)):
                if rows and rows[-1].observation.get("retryable") and rows[-1].usage.get("error"):
                    await asyncio.sleep(min(2, 0.25 * (2**used.retries)))
                reply = await invoke(self.provider, req, self.config.context_window)
        except TimeoutError:
            reply = Reply(error="timeout", retryable=True)
        except Failure as exc:
            reply = Reply(error=exc.code)
        elapsed = round(1000 * (perf_counter() - start), 2)
        async with self.store.transaction("decision_result", write=True) as u:
            r = await get_run(u, rid)
            if r.status not in ACTIVE:
                return
            a = next(x for x in await actions(u, r) if x.id == aid)
            if a.status != "RESERVED":
                return
            reported = (
                self.config.price(reply.inputs, reply.outputs)
                if reply.inputs is not None and reply.outputs is not None
                else None
            )
            a.usage = (
                a.usage
                | reply.model_dump(exclude={"text"})
                | dict(
                    model_ms=elapsed,
                    usage_cost_estimate=str(reported) if reported is not None else None,
                )
            )
            await event(u, r, "MODEL_RESULT", action=str(a.id), **a.usage)
            if reply.invocations:
                generative = [
                    i for i in reply.invocations if i["task"] not in (Task.SCREEN, Task.SAFETY)
                ]
                reservation = reservation.model_copy(
                    update=dict(
                        calls=reservation.calls + max(0, len(generative) - 1),
                        retries=reservation.retries
                        + sum(1 for i in reply.invocations if i["attempt"]),
                        input_tokens=reservation.input_tokens
                        + sum(i["reserved_input"] for i in generative[1:]),
                        output_tokens=reservation.output_tokens
                        + sum(i["reserved_output"] for i in generative[1:]),
                    )
                )
                r.spend = reservation.model_dump(mode="json")
            if reply.error in {
                "resolution_exhausted",
                "campaign_exhausted",
                "campaign_allocation",
                "quota_wait_exhausted",
                "screen_budget",
                "daily_exhausted",
                "minute_exhausted",
                "retry_budget",
                "provider_limit",
                "request_too_large",
            }:
                a.status = "FAILED"
                a.finished = now()
                a.observation = dict(error=reply.error, retryable=False)
                await end(u, r, "BUDGET_EXHAUSTED", reply.error)
                return
            try:
                decision = validate(reply)
            except Failure as exc:
                a.status = "FAILED" if reply.error else "REJECTED"
                a.observation = dict(error=exc.code, retryable=reply.retryable)
                a.finished = now()
                await event(u, r, "DECISION_REJECTED", action=str(a.id), reason=exc.code)
                recover = self.config.provider != "groq_free" and (
                    reply.retryable
                    or exc.code
                    in (
                        "invalid_decision",
                        "invalid_response",
                        "context_length",
                    )
                )
                if (
                    not recover
                    or reservation.retries >= limits.retries
                    or (
                        exc.code == "context_length"
                        and any(x.observation.get("error") == exc.code for x in rows)
                    )
                ):
                    await end(u, r, "ESCALATED", exc.code)
                else:
                    r.spend = r.spend | dict(
                        retries=reservation.retries + 1, stalled=reservation.stalled + 1
                    )
                return
            a.decision = decision.model_dump(mode="json")
            a.status = "PROPOSED"
            await event(
                u,
                r,
                "DECISION",
                action=str(a.id),
                kind_name=decision.action.kind,
                summary=decision.summary,
                evidence=[str(v) for v in decision.evidence],
            )
