"""A single backend action per graph step. Writes and journal completion commit together."""

import asyncio
import json
from time import perf_counter
from uuid import UUID

from pydantic import ValidationError

from resolveos.core.errors import Failure
from resolveos.memory.contracts import Source, digest
from resolveos.memory.evidence import capture
from resolveos.persistence.issues import fetch

from .contracts import Call, Decision, Limits, Reflection, Spend
from .gates import apply, references
from .orchestration import enforce
from .planner import Planner
from .routing import PROFILE
from .service import actions, bound, end, event, get_run, now


class Executor(Planner):
    async def execute(self, rid: UUID, step: int) -> None:
        from resolveos.engineering.operations import finish_job

        job = await self.reserve_or_execute(rid, step)
        if job is not None:
            await finish_job(self.store, rid, step, recover=job)

    async def reserve_or_execute(self, rid: UUID, step: int) -> bool | None:
        async with self.store.transaction("execute_action", write=True) as u:
            r = await get_run(u, rid)
            if r.status != "RUNNING":
                return None
            rows = await actions(u, r)
            a = next((row for row in rows if row.step == step), None)
            if a and a.status == "RUNNING" and "reservation" in a.observation:
                return True
            if not a or a.status != "PROPOSED":
                return None
            issue = await fetch(u.db, u.access, u.issue)
            if now() >= r.deadline:
                a.finished = now()
                a.status = "CANCELLED"
                await end(u, r, "BUDGET_EXHAUSTED", "deadline")
                return None
            d = Decision.model_validate(a.decision)
            x = d.action
            limits = Limits.model_validate(r.limits)
            used = Spend.model_validate(r.spend)
            ctx = await bound(u, r, self.config.crm_organization)
            ctx.action_id = a.id
            start = perf_counter()
            stalled = used.stalled + 1
            attempted = False
            error = None
            fatal = False
            name = x.tool if isinstance(x, Call) else x.kind
            try:
                if r.model == PROFILE:
                    enforce(d, a.usage.get("checks", {}))
                if a.source_version != issue.version or a.memory_version != await u.version():
                    raise Failure(409, "stale_context")
                from .recovery import rechecked

                rows = await rechecked(u, r, ctx, self.config) + rows
                if "repair" in r.capabilities and d.evidence:
                    from resolveos.engineering.registry import investigation

                    from .source_evidence import linked_sources

                    linked = await linked_sources(u, r, (await investigation(u, r.id)).baseline)
                    references(d.evidence, rows + linked)
                else:
                    references(d.evidence, rows)
                if isinstance(x, Call):
                    tool, args = ctx.authorize(x)
                    key = json.dumps(args.model_dump(mode="json"), sort_keys=True)
                    a.fingerprint = digest(f"{name}/{key}/{a.source_version}/{a.memory_version}")
                    previous = [
                        row for row in rows if row.id != a.id and row.fingerprint == a.fingerprint
                    ]
                    if len(previous) >= 2:
                        raise Failure(409, "repeated_action")
                    if used.tools >= limits.tools:
                        raise Failure(429, "tool_limit")
                    if previous and previous[-1].observation.get("error"):
                        if not previous[-1].observation.get("retryable"):
                            raise Failure(409, "not_retryable")
                        if used.retries >= limits.retries:
                            raise Failure(429, "retry_limit")
                        r.spend = r.spend | dict(retries=used.retries + 1)
                    r.spend = r.spend | dict(tools=used.tools + 1)
                    a.status = "RUNNING"
                    attempted = True
                    await event(u, r, "TOOL_AUTHORIZED", name=name, action=str(a.id))
                    async with u.db.begin_nested():
                        async with asyncio.timeout((r.deadline - now()).total_seconds()):
                            result = await tool.execute(ctx, args)
                            a.observation = result.model_dump(mode="json")
                            if tool.operation == "isolated_execution":
                                a.observation = {"reservation": result.data}
                                await event(u, r, "SANDBOX_RESERVED", **result.data)
                                return False
                            if (
                                tool.operation == "repo"
                                or tool.capability == "repair"
                                and tool.effect == "read_only"
                            ):
                                r.spend = r.spend | dict(
                                    repository_reads=used.repository_reads + 1,
                                    source_bytes=used.source_bytes
                                    + len(result.model_dump_json().encode()),
                                )
                            if name in (
                                "dashboard",
                                "audit",
                                "productivity",
                                "breakdown",
                                "policies",
                                "eligibility",
                                "logs",
                            ):
                                raw = json.dumps(result.data, sort_keys=True)
                                src = (
                                    Source.DIAGNOSTIC
                                    if name == "audit"
                                    else Source.LOG
                                    if name == "logs"
                                    else Source.API
                                )
                                proof = await capture(u, src, str(a.id), raw, name, raw=raw)
                                a.observation = a.observation | {"evidence_id": str(proof.id)}
                    if not previous and result.data:
                        stalled = 0
                else:
                    if isinstance(x, Reflection):
                        if used.reflections >= limits.reflections:
                            raise Failure(429, "reflection_limit")
                        r.spend = r.spend | dict(reflections=used.reflections + 1)
                    async with u.db.begin_nested():
                        outcome = await apply(ctx, r, a, d, rows)
                    a.observation = dict(data=outcome, trusted=False)
                    if not any(
                        row.id != a.id
                        and row.decision
                        and row.decision["action"] == d.model_dump(mode="json")["action"]
                        for row in rows
                    ):
                        stalled = 0
                a.status = "SUCCEEDED"
            except (Failure, TimeoutError, ValidationError) as exc:
                # A nested rollback can expire ORM state. Reload before recording the failure.
                await u.db.refresh(a)
                await u.db.refresh(r)
                if isinstance(exc, TimeoutError):
                    exc = Failure(504, "timeout")
                if isinstance(exc, ValidationError):
                    exc = Failure(422, "invalid_arguments")
                error = exc.code
                fatal = exc.status in (403, 429) or (
                    error == "incompatible_handoff"
                    and any(prev.observation.get("error") == error for prev in rows)
                )
                a.status = (
                    "TIMED_OUT"
                    if exc.status == 504
                    else "INFRASTRUCTURE_ERROR"
                    if exc.status == 503
                    else "FAILED"
                    if attempted
                    else "REJECTED"
                )
                a.observation = dict(
                    error=error,
                    retryable=exc.status in (503, 504),
                    feedback={
                        "incompatible_handoff": "Review the current supported classification. Use its compatible specialist and cite its supporting actions, gather more evidence or escalate.",
                        "review_previous_reply": "Review the question and following human message. Ask only for a distinct unresolved detail.",
                        "redundant_question": "Use existing replies. Unknown leaves an evidence gap. Check another authorized source or escalate the gap without rephrasing the question.",
                        "needs_review": "Review the recorded counterevidence and source scope. If unresolved, seek independent human assistance. Never delete conflicts to force commitment.",
                        "insufficient_evidence": "Read comparable authorized observations. Collections require scope-matched totals, details and the current definition. For calling, compare eligibility and policy. For activity, compare attempted and subset counts against the report. If no supported comparison is available, escalate with the missing evidence.",
                    }.get(error, "Reassess evidence or escalate. Never circumvent a denial."),
                )
            a.finished = now()
            r.spend = r.spend | dict(stalled=stalled)
            await event(
                u,
                r,
                "ACTION_RESULT",
                action=str(a.id),
                name=name,
                status=a.status,
                reason=error,
                duration_ms=round(1000 * (perf_counter() - start), 2),
                observation=a.observation,
            )
            if error == "insufficient_verification_coverage":
                await end(
                    u,
                    r,
                    "HANDOFF_REQUIRED",
                    "INSUFFICIENT_VERIFICATION",
                    verified_resolution=False,
                    next_step="Register a protected profile for this requirement",
                )
            elif fatal:
                await end(
                    u,
                    r,
                    "BUDGET_EXHAUSTED"
                    if error
                    in (
                        "tool_limit",
                        "reflection_limit",
                        "retry_limit",
                        "repair_limit",
                        "sandbox_budget",
                    )
                    else "ESCALATED",
                    error or "denied",
                )
        return None
