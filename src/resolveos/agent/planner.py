"""Assemble minimal untrusted inputs and reserve each model attempt durably."""

import asyncio
import json
from copy import deepcopy
from datetime import timedelta
from time import perf_counter
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.memory.context import Window
from resolveos.memory.contracts import digest, safe
from resolveos.memory.sources import Hit, Query
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch

from .clarifications import linked_answers
from .contracts import ACTIVE, Limits, Spend
from .gateway import Config, Provider, Reply, Request, compact_schema, invoke, validate
from .models import Action, Interrupt, Progress, Run
from .policy import CORRECTIONS
from .prompt import VERSION
from .routing import Resolution, Task
from .screening import observations
from .service import (
    Lifecycle,
    actions,
    bound,
    capacity_window_open,
    end,
    event,
    get_run,
    now,
    total,
)
from .source_evidence import linked_sources, source_context
from .tools import Scope


def visibility(u: Unit, scope: Scope, config: Config) -> str:
    return digest(
        json.dumps(
            [
                str(u.org),
                str(u.issue),
                str(u.actor),
                u.access.role,
                sorted(scope.allowed()),
                str(config.crm_organization),
            ]
        )
    )


def decision_context(req: Request) -> str:
    """The rejected request remains charged. Only its spend counters can change."""
    data = json.loads(req.inputs)
    data["untrusted"]["budget"].pop("used")
    return digest(json.dumps(data, sort_keys=True, separators=(",", ":")))


def rate_limited_selection(reply: Reply, req: Request) -> bool:
    """A definitive throttling response before a decision, never a timeout or verdict."""
    if not req.resolution or len(reply.invocations) != 1:
        return False
    resolution = req.resolution
    event = reply.invocations[0]
    checks = reply.checks
    return bool(
        reply.error == "rate_limit"
        and not reply.text
        and not resolution.engineering
        and not resolution.decision_scope
        and not resolution.format_retry
        and not resolution.intake_retry
        and resolution.retries > 0
        and checks.get("guard") == "passed"
        and checks.get("guard_backend") == "local"
        and checks.get("sent") is True
        and checks.get("attempted") == 1
        and checks.get("validation_phase") == "provider"
        and checks.get("independent_review_invoked") is False
        and checks.get("action_family") is None
        and checks.get("safety_allow") is None
        and event.get("resolution") == str(resolution.id)
        and event.get("correlation") == str(req.correlation)
        and event.get("status") == 429
        and event.get("outcome") == "rate_limit"
        and event.get("attempt") == 0
        and not event.get("fallback")
        and event.get("task") in {Task.SELECT, Task.CLARIFY, Task.REASON, Task.CLASSIFY}
    )


def format_correction(rows: list[Action]) -> bool:
    return bool(
        rows
        and rows[-1].status == "REJECTED"
        and rows[-1].observation.get("error") == "format_retry"
    )


async def retry_transport(u: Unit, r: Run) -> bool:
    from .intake import stamp
    from .recovery import READ_ESCALATION, READ_FORMAT

    previous = await stamp(u, r.id)
    return bool(
        previous
        and not previous.detail.get("unsent_action")
        and previous.detail.get("stage") == "reassessment"
        and previous.detail.get("retry_of")
        and previous.detail.get("evidence_gap") in {None, READ_FORMAT, READ_ESCALATION}
    )


async def product_message(u: Unit, hit: Hit) -> str:
    """Resolve a clipped search preview before screening a product decision."""
    if not hit.truncated:
        return hit.body
    from resolveos.persistence.models import Message

    row = await u.get(Message, hit.id)
    if (
        hit.source != "message"
        or hit.issue_id != u.issue
        or row.actor_user_id != hit.actor
        or not row.content.startswith(hit.body)
        or len(row.content) <= len(hit.body)
    ):
        raise Failure(409, "product_scope_changed")
    return safe(row.content)


async def build(c: Scope, r: Run, rows: list[Action], cfg: Config, aid: UUID) -> Request:
    product = "product" in r.capabilities
    latest = (
        await c.memory.search(Query(mode="recent", source="message", limit=6 if product else 3))
    ).hits
    compressed = any(a.observation.get("error") == "context_length" for a in rows)
    u = c.unit
    messages = [
        dict(
            id=str(h.id),
            body=await product_message(u, h) if product else h.body,
            actor=str(h.actor),
        )
        for h in latest
    ]
    prior_runs = {a.run_id for a in rows if a.run_id != r.id}
    answer_runs = set(prior_runs)
    prior_escalation = None
    prior_finding = None
    answered_history = False
    inventory = False
    if (
        prior_runs or (cfg.provider == "groq_free" and "product" not in r.capabilities)
    ) and "repair" not in r.capabilities:
        from .intake import stamp
        from .recovery import (
            ANSWER_HISTORY,
            CLARIFIED,
            PROVISIONAL,
            READ_ESCALATION,
            READ_FORMAT,
            UNSENT,
            operator_read_hold,
        )

        recovery = await stamp(u, r.id)
        if recovery and recovery.detail.get("unsent_action"):
            recovery = await stamp(u, UUID(recovery.detail["prior"]))
        if recovery and recovery.detail.get("capability_receipt"):
            inventory = True
            stopped = await get_run(u, UUID(recovery.detail["prior"]))
            answer_runs.add(stopped.id)
            prior_escalation = stopped.conclusion["next_step"]
            recovery = await stamp(u, stopped.id)
            if recovery and recovery.detail.get("unsent_action"):
                recovery = await stamp(u, UUID(recovery.detail["prior"]))
        if recovery and recovery.detail.get("evidence_gap") == ANSWER_HISTORY:
            answered_history = True
            answer_runs.add(UUID(recovery.detail["prior"]))
        if recovery and recovery.detail.get("evidence_gap") == PROVISIONAL:
            held = await get_run(u, UUID(recovery.detail["retry_of"]))
            prior_finding = held.disposition
            recovery = await stamp(u, held.id)
        if recovery and recovery.detail.get("evidence_gap") == UNSENT:
            interrupted = UUID(recovery.detail["retry_of"])
            answer_runs.add(interrupted)
            recovery = await stamp(u, interrupted)
        if recovery and recovery.detail.get("evidence_gap") == READ_ESCALATION:
            stopped = await get_run(u, UUID(recovery.detail["retry_of"]))
            previous = await actions(u, stopped)
            if len(previous) != 1 or not operator_read_hold(previous[0]):
                raise Failure(409, "stale_continuation")
            prior_escalation = (
                prior_escalation or (previous[0].decision or {})["action"]["next_step"]
            )
            recovery = await stamp(u, stopped.id)
        if recovery and recovery.detail.get("evidence_gap") == READ_FORMAT:
            interrupted = UUID(recovery.detail["retry_of"])
            answer_runs.add(interrupted)
            recovery = await stamp(u, interrupted)
        if recovery and recovery.detail.get("evidence_gap") == CLARIFIED:
            answer_runs.add(UUID(recovery.detail["retry_of"]))
    handoff: dict[str, Any] | None = None
    carried: list[Action] = []
    if "repair" in r.capabilities and cfg.options.protect_repair:
        from .continuation import handoff_sources, prior_inspection
        from .intake import stamp

        link = await stamp(u, r.id)
        if link and link.detail.get("stage") == "engineering" and link.detail.get("prior"):
            origin = await get_run(u, UUID(link.detail["prior"]))
            sources = await handoff_sources(u, origin)
            # The classification handoff transfers answers, never its action IDs.
            answer_runs.update(row.run_id for row in sources)
            answer_runs.add(origin.id)
            handoff = {
                k: origin.disposition[k]
                for k in ("label", "reason", "comparison", "missing", "alternative", "certainty")
                if k in origin.disposition
            }
            handoff.update(
                issue_version=link.detail["confirmed_version"],
                sources=sorted(row.decision["action"]["tool"] for row in sources if row.decision),
                handoff_recorded=link.created_at.isoformat(),
            )
            repair = cfg.options.repair_link
            if repair and repair.source_run:
                if link.detail.get("retry_of") != str(repair.predecessor) or not link.detail.get(
                    "source_refs"
                ):
                    raise Failure(409, "stale_handoff")
            elif repair and repair.source_checkpoint and not rows:
                if link.detail.get("retry_of") != str(repair.source_checkpoint):
                    raise Failure(409, "stale_handoff")
                handoff["prior_inspection"] = await prior_inspection(u, repair.source_checkpoint)
    responses = list(
        await u.db.scalars(
            select(Interrupt)
            .where(
                Interrupt.organization_id == u.org,
                Interrupt.issue_id == u.issue,
                (Interrupt.run_id == r.id)
                | (
                    Interrupt.run_id.in_(answer_runs)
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
    answers = await linked_answers(u, responses)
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
                interrupt=str(i.id),
                question_id=str(i.question_id) if i.question_id else None,
                **answers.get(str(i.reply_id), {"response": reviews.get(str(i.id))}),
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
    if prior_escalation:
        inputs["prior_escalation"] = prior_escalation
    if answered_history:
        inputs["answered_history"] = True
    if prior_finding:
        inputs["prior_finding"] = prior_finding
    if rows and rows[-1].observation.get("correction"):
        last = rows[-1]
        if (
            last.run_id != r.id
            or last.source_version != (await fetch(u.db, u.access, u.issue)).version
            or last.memory_version != await u.version()
        ):
            raise Failure(409, "stale_correction")
        inputs["correction"] = last.observation["correction"]
        for source, stored in zip(rows[-8:], inputs["recent"], strict=True):
            if source in rows[-4:-1] and source.status == "SUCCEEDED":
                stored["observation"] = source.observation
    if prior_runs or r.disposition.get("committed"):
        # Classification consumes a history slot. Keep its supporting observations
        # citable during handoff, including on an uninterrupted first investigation.
        for row, item in zip(rows[-8:], inputs["recent"], strict=True):
            if row.run_id in prior_runs or str(row.id) in r.disposition.get("evidence", []):
                item["observation"] = row.observation
            if r.disposition and row.observation.get("data") == r.disposition:
                item["observation"] = {"same_as": "classification"}
        verified = [str(a.id) for a in rows if a.run_id in prior_runs and a.status == "SUCCEEDED"]
        if verified:
            inputs["rechecked"] = verified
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
        if handoff:
            inputs["engineering"]["intake"] = handoff
        proofs = await entries(u, i, Verification)
        if proofs and proofs[-1].status == "FAILED":
            # A reflection and a failed edit can displace the inspected source.
            # Keep the most recent inspection citable against this same baseline.
            for source, projected in reversed(list(zip(rows[-8:], inputs["recent"], strict=True))):
                if (
                    source.status == "SUCCEEDED"
                    and (source.decision or {}).get("action", {}).get("tool") == "inspect_symbol"
                ):
                    projected["observation"] = source.observation
                    break
        if cfg.options.repair_link and cfg.options.repair_link.source_run:
            carried = await linked_sources(u, r, i.baseline)
            if not carried:
                raise Failure(409, "stale_handoff")
            inputs["engineering"]["source_resume"] = True
            inputs["recent"] = source_context(carried) + inputs["recent"]
        if proofs and proofs[-1].status == "PASSED":
            _, _, inputs["review_packet"] = await evidence(u, r, i)
    for entry in inputs["recent"]:
        observation = entry["observation"]
        if (entry.get("decision") or {}).get("action", {}).get("tool") == "archive":
            from resolveos.flow.history import current

            if not await current(u, observation.get("data", {}).get("hits", [])):
                entry["observation"] = {"error": "history_inactive"}
                continue
        if "evidence_id" in observation:
            # Memory lookup IDs are distinct from action citations. Never alter the journal.
            copy = observation.copy()
            copy["memory_proof_id"] = copy.pop("evidence_id")
            entry["observation"] = copy

    # Keep the schema constraints and emit one copy per argument type.
    tools = c.discover()
    if inventory:
        # Existing archive and business evidence is already present. The new
        # owner scope permits only the repository's registered inspection tools.
        tools = [
            t
            for t in tools
            if t["name"] in {"repo_search", "repo_read", "repo_files", "repo_metadata"}
        ]
        if not tools or not prior_finding or not prior_escalation:
            raise Failure(409, "stale_recovery")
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
    if answer_runs:
        for received in inputs["human"]:
            if received["question"]:
                seen[received["question"]] = "human.question"
    for msg in messages:
        if msg["id"] in answers and not answers[msg["id"]]["truncated"]:
            seen[msg.pop("body")] = msg["id"]
            msg["same_as"] = "human.response"
        elif msg["body"] in seen:
            msg["same_as"] = seen[msg.pop("body")]
        else:
            seen[msg["body"]] = msg["id"]

    def request(blocks: list[object]) -> Request:
        data = dict(tools=tools, schemas=schemas, untrusted=inputs, memory=blocks)
        if (
            prior_runs
            and cfg.provider == "groq_free"
            and not product
            and "repair" not in r.capabilities
            and any(i.run_id == r.id and i.status == "ANSWER" for i in responses)
        ):
            # Size the same registry and evidence the gateway will screen.
            # Projection must never mutate the stored observations or tool definitions.
            from .orchestration import compact

            data = compact(deepcopy(data))
        if "engineering" in inputs and cfg.provider == "groq_free":
            from resolveos.engineering.intelligence import engineering_input

            data = engineering_input(data)
        # The journal can outlive an observation in the prompt. Constrain the wire
        # schema to the same visible evidence the live validator can verify.
        visible = observations(data)
        body = json.dumps(
            data,
            ensure_ascii=False,
            default=str,
            separators=(",", ":"),
        )
        return Request(
            correlation=aid,
            classification_write="write" in c.allowed(),
            model=r.model,
            inputs=safe(body),
            output=cfg.max_output_tokens,
            timeout=cfg.timeout_seconds,
            citations=tuple(
                a.id for a in carried + rows[-8:] if a.finished and str(a.id) in visible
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

    async def decide(self, rid: UUID, step: int) -> bool:
        async with self.store.transaction("decision_reserve", write=True) as u:
            r = await get_run(u, rid)
            if r.status not in ("CREATED", "RUNNING"):
                return False
            rows = await actions(u, r)
            prior = next((a for a in rows if a.step == step), None)
            waiting = r.conclusion.get("capacity_wait")
            if waiting:
                from .quota import Ledger

                issue = await fetch(u.db, u.access, u.issue)
                if (
                    "flow_job" not in u.metrics
                    or not prior
                    or prior.status != "RESERVED"
                    or waiting["action"] != str(prior.id)
                    or waiting["step"] != step
                    or waiting["campaign"] != self.config.options.campaign
                    or prior.source_version != issue.version
                    or prior.memory_version != await u.version()
                    or r.waiting_since is None
                    or not capacity_window_open(r, waiting)
                ):
                    raise Failure(409, "stale_capacity_checkpoint")
                await asyncio.to_thread(Ledger(self.config.options).require_unsent, rid, prior.id)
                r.deadline += now() - r.waiting_since
                rows = rows[:-1]
            elif prior:
                if prior.status == "RESERVED":
                    prior.finished = now()
                    prior.status = "UNKNOWN_OUTCOME"
                    await end(u, r, "ESCALATED", "interrupted_model_call")
                return False
            if step != len(rows) + 1:
                raise Failure(409, "journal_gap")
            limits = Limits.model_validate(r.limits)
            used = Spend.model_validate(r.spend)
            issue_calls = (await total(u))["calls"]
            if used.calls >= limits.calls or issue_calls >= 100 or now() >= r.deadline:
                await end(u, r, "BUDGET_EXHAUSTED", "call_or_time_limit")
                return False
            if used.stalled >= 3:
                await end(u, r, "ESCALATED", "no_progress")
                return False
            r.status = "RUNNING"
            scope = await bound(u, r, self.config.crm_organization)
            aid = prior.id if prior else uuid4()
            u.metrics.update(run=str(rid), action=str(aid), step=step)
            started = perf_counter()
            try:
                from .intake import stamp
                from .recovery import rechecked

                fresh = await rechecked(u, r, scope, self.config, first=step == 1)
                # Revalidation can spend tools before the first model reservation.
                used = Spend.model_validate(r.spend)
                origin = await stamp(u, r.id) if not rows else None
                object_selection = bool(origin and origin.detail.get("format_receipt"))
                if object_selection and not waiting:
                    if used.retries >= min(limits.retries, self.config.options.retries):
                        raise Failure(409, "retry_limit")
                    used = used.model_copy(update=dict(retries=used.retries + 1))
                if origin and origin.detail.get("report_receipt"):
                    from .recovery import pending_report

                    # rechecked() reconciled the original charge and the exact decision.
                    # Pass through the ordinary executor for authorization and tool limits.
                    stopped = await get_run(u, UUID(origin.detail["retry_of"]))
                    source = pending_report(await actions(u, stopped))
                    await u.insert(
                        Action(
                            **u.keys,
                            id=aid,
                            run_id=rid,
                            step=step,
                            status="PROPOSED",
                            decision=source.decision,
                            source_version=source.source_version,
                            memory_version=source.memory_version,
                            usage=dict(
                                source_action=str(source.id),
                                checks=source.usage["checks"],
                                invocations=[],
                                inputs=0,
                                outputs=0,
                            ),
                        )
                    )
                    await event(u, r, "DECISION_REUSED", action=str(aid), source=str(source.id))
                    return False
                intake_retry = bool(origin and origin.detail.get("intake_receipt"))
                if intake_retry and origin:
                    from resolveos.flow.contracts import Settings

                    from .recovery import read_receipt

                    previous = await get_run(u, UUID(origin.detail["prior"]))
                    token, failed = await read_receipt(u, previous, Settings(), self.config)
                    if (
                        token != origin.detail["intake_receipt"]
                        or previous.objective != r.objective
                        or previous.capabilities != r.capabilities
                        or previous.actor_id != r.actor_id
                    ):
                        raise Failure(409, "stale_continuation")
                    fresh = [failed]
                intake_checkpoint = (
                    origin is not None
                    and origin.detail.get("stage") == "investigation"
                    and bool(origin.detail.get("unsent_action"))
                )
                if origin and intake_checkpoint:
                    from resolveos.flow.contracts import Settings

                    from .unsent import revalidate

                    fresh = await revalidate(
                        u, r, scope, origin, Settings(), self.config, first=True
                    )
                request_run = r
                if fresh and origin and origin.detail.get("unsent_action"):
                    # Preserve the prior evidence projection without copying its
                    # provisional disposition into a new authoritative record.
                    request_run = await get_run(u, UUID(origin.detail["prior"]))
                throttled = (
                    rows[-1]
                    if rows
                    and rows[-1].status == "REJECTED"
                    and rows[-1].observation.get("error") == "provider_cooldown"
                    else None
                )
                visible_rows = rows[:-1] if throttled else rows
                req = await build(scope, request_run, fresh + visible_rows, self.config, aid)
                if throttled and (
                    throttled.decision is not None
                    or throttled.source_version != (await fetch(u.db, u.access, u.issue)).version
                    or throttled.memory_version != await u.version()
                    or throttled.observation["visibility"] != visibility(u, scope, self.config)
                    or throttled.observation["context"] != decision_context(req)
                ):
                    raise Failure(409, "stale_capacity_context")
                if origin and intake_checkpoint:
                    parent = await get_run(u, UUID(origin.detail["prior"]))
                    wait = parent.conclusion["capacity_wait"]
                    if (
                        visibility(u, scope, self.config) != wait["visibility"]
                        or digest(req.inputs) != wait["context"]
                    ):
                        raise Failure(409, "stale_capacity_context")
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
                                intake_retry=intake_retry,
                                format_retry=bool(
                                    object_selection
                                    or format_correction(fresh if request_run is not r else rows)
                                    or not rows
                                    and fresh
                                    and await retry_transport(u, r)
                                ),
                                engineering="repair" in r.capabilities,
                                decision_scope=self.config.options.decision_scope,
                                visibility=visibility(u, scope, self.config),
                                calls=min(limits.calls, 100 - issue_calls + used.calls),
                                inputs=limits.input_tokens,
                                outputs=limits.output_tokens,
                                retries=0
                                if throttled
                                or intake_retry
                                or (origin and origin.detail.get("reply_receipt"))
                                else limits.retries,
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
                return False
            cost = self.config.price(req.estimate, req.output)
            if waiting and (
                not req.resolution
                or req.resolution.visibility != waiting["visibility"]
                or digest(req.inputs) != waiting["context"]
            ):
                raise Failure(409, "stale_capacity_context")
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
                return False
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
            if prior:
                prior.usage = usage
                prior.observation = {}
                r.conclusion = {}
                r.waiting_since = None
                await event(u, r, "CAPACITY_RESUMED", action=str(aid), step=step)
            else:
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
                return False
            a = next(x for x in await actions(u, r) if x.id == aid)
            if a.status != "RESERVED":
                return False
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
            if (
                reply.checks.get("local_refusal")
                in {
                    "minute_exhausted",
                    "daily_exhausted",
                    "provider_limit",
                    "circuit_open",
                    "local_guard_unavailable",
                    "local_guard_timeout",
                }
                and reply.error
                in {
                    "quota_wait_exhausted",
                    "local_guard_unavailable",
                    "local_guard_timeout",
                    "minute_exhausted",
                    "daily_exhausted",
                    "provider_limit",
                    "circuit_open",
                }
                and reply.checks.get("sent") is False
                and not reply.invocations
                and req.resolution
                and "flow_job" in u.metrics
                and self.config.provider == "groq_free"
            ):
                delay = reply.checks.get("delay_seconds", 0)
                r.waiting_since = now()
                r.spend = used.model_dump(mode="json")
                marker = dict(
                    action=str(a.id),
                    step=step,
                    campaign=self.config.options.campaign,
                    reason=reply.checks["local_refusal"],
                    defer_seconds=delay if self.config.options.guard_backend == "local" else 0,
                    required=reply.checks.get("required"),
                    phase=reply.checks.get("phase"),
                    role=reply.checks.get("pending_task"),
                    model=reply.checks.get("pending_model"),
                    eligible=(r.waiting_since + timedelta(seconds=delay)).isoformat()
                    if delay > 0
                    else None,
                    context=digest(req.inputs),
                    visibility=req.resolution.visibility,
                )
                r.conclusion = {"capacity_wait": marker}
                await event(u, r, "CAPACITY_WAIT", **marker)
                return True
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
            if (
                reply.error == "rate_limit"
                and self.config.provider == "groq_free"
                and self.config.options.campaign
                and self.config.options.guard_backend == "local"
                and "flow_job" in u.metrics
                and not {"repair", "product"}.intersection(r.capabilities)
                and req.resolution
                and rate_limited_selection(reply, req)
                and reservation.retries < limits.retries
                and reservation.calls < limits.calls
                and not any(row.observation.get("error") == "provider_cooldown" for row in rows)
            ):
                # Never recycle a sent correlation. Keep the 429 receipt and its
                # full debit, then let the next unsent reservation check cooldown.
                a.status = "REJECTED"
                a.finished = now()
                a.observation = dict(
                    error="provider_cooldown",
                    retryable=False,
                    context=decision_context(req),
                    visibility=req.resolution.visibility,
                )
                r.spend = r.spend | {"retries": reservation.retries + 1}
                await event(u, r, "DECISION_REJECTED", action=str(a.id), reason="provider_cooldown")
                return False
            if (
                reply.error
                in {"quota_wait_exhausted", "daily_exhausted", "minute_exhausted", "provider_limit"}
                and reply.checks.get("local_refusal")
                in {"daily_exhausted", "minute_exhausted", "provider_limit"}
                and self.config.options.guard_backend == "local"
                and reply.checks.get("sent") is False
                and len(reply.invocations) == 1
                and not reply.checks.get("independent_review_invoked")
                and not intake_retry
                and reply.invocations[0].get("status") == 400
                and reply.invocations[0].get("response_format") == "json_schema"
                and reply.invocations[0].get("outcome")
                in {
                    "json_validate_failed",
                    "tool_use_failed",
                    "unsupported_schema",
                    "response_format",
                }
                and reply.invocations[0].get("task") not in {Task.SAFETY, Task.VERIFY, Task.SCREEN}
                and reservation.retries < limits.retries
                and reservation.calls < limits.calls
            ):
                # Never reissue a sent ticket. Close the rejected action and
                # let a new, metered format correction defer before its own send.
                a.status = "REJECTED"
                a.finished = now()
                a.observation = {
                    "error": "format_retry",
                    "retryable": False,
                    "feedback": "Return a single locally validated JSON decision, no native tools.",
                }
                r.spend = r.spend | dict(
                    retries=reservation.retries + 1, stalled=reservation.stalled + 1
                )
                await event(u, r, "DECISION_REJECTED", action=str(a.id), reason="format_retry")
                return False
            if (
                reply.error in CORRECTIONS
                and reply.checks.get("validation_phase") == CORRECTIONS[reply.error][0]
                and not reply.checks.get("independent_review_invoked")
                and (
                    not self.config.options.decision_scope
                    or reply.error == "conflicting_evidence_roles"
                )
            ):
                feedback = CORRECTIONS[reply.error][1]

                a.status = "REJECTED"
                a.finished = now()
                a.observation = dict(error=reply.error, retryable=False, feedback=feedback)
                await event(u, r, "DECISION_REJECTED", action=str(a.id), reason=reply.error)
                if (
                    reservation.retries >= limits.retries
                    or any(x.observation.get("correction") for x in rows)
                    or reservation.calls >= limits.calls
                    or now() >= r.deadline
                ):
                    await end(
                        u,
                        r,
                        "ESCALATED",
                        reply.error,
                        next_step=feedback,
                    )
                else:
                    a.observation = a.observation | {
                        "correction": {
                            "reason": reply.error,
                            "overlap": reply.checks.get("conflicting_ids", []),
                        }
                    }
                    r.spend = r.spend | dict(
                        retries=reservation.retries + 1, stalled=reservation.stalled + 1
                    )
                return False
            if reply.error in {"network", "timeout"} and self.config.provider == "groq_free":
                a.status = "UNKNOWN_OUTCOME"
                a.finished = now()
                a.observation = {"error": reply.error, "retryable": False}
                await end(u, r, "ESCALATED", "reconciliation_required")
                return False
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
                return False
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
                return False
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

        return False
