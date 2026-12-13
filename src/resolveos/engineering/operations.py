"""ResolveCore handlers. Commit a reservation before invoking a sandbox."""

import asyncio
import json
from uuid import UUID

from pydantic import BaseModel

from resolveos.agent.contracts import Decision
from resolveos.agent.gates import references, tool
from resolveos.agent.routing import PRIMARY, PROFILE
from resolveos.agent.service import actions, bound, end, event, get_run, now
from resolveos.agent.tools import Scope
from resolveos.core.errors import Failure
from resolveos.memory.contracts import Kind, Proposal, Source, State
from resolveos.memory.evidence import capture
from resolveos.memory.models import Record
from resolveos.memory.store import Store
from resolveos.persistence.issues import fetch
from resolveos.sandbox import controller
from resolveos.sandbox.workspace import Workspace, digest

from .candidate import checked, identity, prepare
from .contracts import Candidate, Hypothesis
from .index import Inspect, Locate, inspect, locate, overview
from .models import Attempt, Details, Verification
from .registry import approved, entries, investigation
from .verification import Assessment, Job, assess, receipt, verify_stored


async def perform(c: Scope, name: str, args: BaseModel) -> Details:
    u = c.unit
    if not c.run_id or "repair" not in c.allowed():
        raise Failure(403, "permission_denied")
    r = await get_run(u, c.run_id)
    i = await investigation(u, r.id)
    files = approved(u, i.baseline)
    rows = await actions(u, r)
    a = next((x for x in rows if x.id == c.action_id and x.status == "RUNNING"), None)
    if not a or r.status != "RUNNING" or tool(a) != name:
        raise Failure(403, "inactive")
    d = Decision.model_validate(a.decision)
    from resolveos.agent.source_evidence import linked_sources

    evidence_rows = rows + await linked_sources(u, r, i.baseline)
    refs = references(d.evidence, evidence_rows)
    if name == "overview":
        return overview(files)
    if isinstance(args, Locate):
        return locate(
            files,
            args,
            r.objective
            + " "
            + i.objective["observed"]
            + " "
            + " ".join(str(x.observation.get("data", {}))[:300] for x in refs),
        )
    if isinstance(args, Inspect):
        return inspect(files, args)
    if isinstance(args, Hypothesis):
        references(args.contrary, evidence_rows)
        source = inspect(files, Inspect(symbol=args.symbol))
        if not source["start"] <= args.line <= source["end"] or not any(
            tool(x) == "inspect_symbol"
            and x.observation.get("data", {}).get("symbol") == args.symbol
            and not x.observation.get("truncated")
            and (observed := x.observation["data"])["first"]
            <= args.line
            < observed["first"] + len(observed["source"].splitlines())
            for x in refs
        ):
            raise Failure(422, "inspect_and_cite_symbol")
        record = await c.memory.core.propose(
            Proposal(
                kind=Kind.HYPOTHESIS,
                body=f"{args.cause} at {args.symbol} line {args.line}. Uncertainty {args.uncertainty}. Source {a.id}",
            )
        )
        return dict(
            hypothesis=str(a.id),
            record=str(record.id),
            baseline=i.baseline,
            sha=source["sha"],
            **args.model_dump(mode="json"),
        )
    attempts = await entries(u, i, Attempt)
    proofs = await entries(u, i, Verification)
    base = next((x for x in proofs if not x.attempt_id), None)
    last = attempts[-1] if attempts else None
    previous = next((x for x in proofs if last and x.attempt_id == last.id), None)
    if isinstance(args, Candidate):
        if r.disposition.get("disposition") == "INTENTIONAL_POLICY_RESTRICTION" or any(
            row.get("committed") and row.get("disposition") == "INTENTIONAL_POLICY_RESTRICTION"
            for row in c.history[:1]
        ):
            raise Failure(403, "policy_review_required")
        if r.model == PROFILE and a.usage["checks"].get("proposer") != PRIMARY:
            raise Failure(403, "independent_roles_required")
        if len(attempts) >= 3:
            raise Failure(429, "repair_limit")
        hypothesis = next(
            (x for x in refs if x.id == args.hypothesis and tool(x) == "hypothesis"), None
        )
        if not hypothesis:
            raise Failure(422, "cite_hypothesis")
        info = hypothesis.observation["data"]
        if (await u.get(Record, UUID(info["record"]))).state != State.UNVERIFIED or not any(
            change.path == info["symbol"].split(":")[0] for change in args.patch.edits
        ):
            raise Failure(409, "hypothesis_mismatch")
        if last and (
            not previous
            or previous.status != "FAILED"
            or not any(
                x.status == "SUCCEEDED"
                and x.step < hypothesis.step
                and (x.decision or {}).get("action", {}).get("failed_action") == str(previous.id)
                for x in rows
            )
        ):
            raise Failure(409, "reflect_and_revise_first")
        ws = prepare(i, a.id, files, args, {x.candidate for x in attempts})
        proposal = dict(
            change=args.model_dump(mode="json"),
            hypothesis=info,
            evidence=hypothesis.decision["evidence"] if hypothesis.decision else [],
            model=a.usage.get("checks", {}).get("proposer", r.model),
            version=a.source_version,
        )
        attempt = await u.insert(
            Attempt(
                **u.keys,
                id=a.id,
                investigation_id=i.id,
                number=len(attempts) + 1,
                workspace=ws.id,
                candidate=digest(ws.files),
                patch=ws.patch_id,
                diff=ws.diff(),
                proposal=proposal,
            )
        )
        r.spend = r.spend | dict(attempts=attempt.number)
        await event(u, r, "CANDIDATE_PREPARED", attempt=str(a.id), digest=attempt.candidate)
        return dict(
            attempt=str(a.id),
            candidate=attempt.candidate,
            number=attempt.number,
            diff=attempt.diff,
            status="UNVERIFIED",
        )
    if name == "candidate_diff" and last:
        return dict(diff=checked(i, last).diff(), candidate=last.candidate)
    if name == "patch_review":
        from .review import request

        return await request(c, r, a, i)
    if i.profile == "investigate_only" and name in {"reproduce", "verify_candidate"}:
        raise Failure(409, "insufficient_verification_coverage")
    if name == "reproduce" and not base:
        wid = identity(i, a.id)
        from resolveos.sandbox.workspace import root

        ws = (
            Workspace.load(wid)
            if (root() / str(wid)).exists()
            else Workspace.create(u.issue, identity=wid)
        )
        if ws.status != "CREATED" or ws.issue_id != u.issue or digest(ws.files) != i.baseline:
            raise Failure(409, "stale_baseline")
        last = None
    elif name == "verify_candidate" and base and last and not previous:
        if base.status != "REPRODUCED":
            raise Failure(409, "baseline_not_reproduced")
        verify_stored(i, base, None)
        ws = checked(i, last)
    else:
        raise Failure(409, "missing_or_repeated_verification")
    seconds = min(90, int((r.deadline - now()).total_seconds()) - 5)
    if seconds < 5:
        raise Failure(429, "sandbox_budget")
    r.spend = r.spend | dict(executions=r.spend.get("executions", 0) + 1)
    return Job(
        operation=a.id,
        workspace=ws.id,
        candidate=digest(ws.files),
        attempt=last.id if last else None,
        profile=i.profile,
        timeout=seconds,
    ).model_dump(mode="json")


async def finish_job(store: Store, rid: UUID, step: int, *, recover: bool) -> None:
    async with store.transaction("sandbox_dispatch") as u:
        r = await get_run(u, rid)
        a = (await actions(u, r))[step - 1]
        if r.status != "RUNNING" or a.status != "RUNNING":
            return
        job = Job.model_validate(a.observation["reservation"])
        i = await investigation(u, r.id)
        approved(u, i.baseline)
        if job.operation != a.id or job.profile != i.profile:
            raise Failure(409, "reservation_mismatch")
        timeout = min(job.timeout, int((r.deadline - now()).total_seconds()) - 2)
        issue = await fetch(u.db, u.access, u.issue)
        if a.source_version != issue.version or a.memory_version != await u.version():
            timeout = 0
    if not recover and timeout > 0:
        try:
            await asyncio.to_thread(
                controller.run,
                job.workspace,
                job.profile,
                timeout,
                operation=job.operation,
                expected=job.candidate,
            )
        except (ValueError, OSError):
            # A result may still have been flushed before the worker failed.
            pass
    async with store.transaction("sandbox_result", write=True) as u:
        r = await get_run(u, rid)
        a = (await actions(u, r))[step - 1]
        if a.status != "RUNNING" or r.status != "RUNNING":
            return
        i = await investigation(u, rid)
        attempts = await entries(u, i, Attempt)
        attempt = next((x for x in attempts if x.id == job.attempt), None)
        details: Details = dict(job=job.model_dump(mode="json"))
        duration = 0
        try:
            approved(u, i.baseline)
            base = None
            if job.attempt:
                baseline = next(
                    (x for x in await entries(u, i, Verification) if x.attempt_id is None), None
                )
                if not baseline or not attempt:
                    raise Failure(409, "missing_baseline")
                base = verify_stored(i, baseline, None)
            result, details = receipt(i, job, attempt)
            duration = result.duration_ms
            verdict = assess(result, base)
        except (Failure, OSError, ValueError, KeyError):
            verdict = Assessment(
                outcome="UNKNOWN_OUTCOME" if recover else "INSUFFICIENT_VERIFICATION"
            )
        issue = await fetch(u.db, u.access, u.issue)
        if (
            now() >= r.deadline
            or issue.version != a.source_version
            or a.memory_version != await u.version()
        ):
            verdict = Assessment(outcome="CANCELLED")
        status = verdict.outcome
        report = details | dict(assessment=verdict.model_dump())
        await u.insert(
            Verification(
                **u.keys,
                id=a.id,
                investigation_id=i.id,
                attempt_id=job.attempt,
                workspace=job.workspace,
                candidate=job.candidate,
                status=status,
                report=report,
            )
        )
        body = f"Protected execution {a.id} {status}. Remaining {verdict.remaining}. Regressions {verdict.regressions}"
        proof = await capture(
            u,
            Source.EXECUTION,
            str(a.id),
            body,
            i.profile,
            raw=json.dumps(report, sort_keys=True),
            outcome=status,
        )
        if attempt and status == "FAILED":
            ctx = await bound(u, r, None)
            await ctx.memory.core.propose(
                Proposal(kind=Kind.ATTEMPT, body=body, evidence_id=proof.id)
            )
            record = UUID(attempt.proposal["hypothesis"]["record"])
            if (await u.get(Record, record)).state == State.UNVERIFIED:
                await ctx.memory.core.reject(
                    record, "Insufficient explanation for observed protected failure"
                )
        a.observation = dict(
            data=dict(
                verification=str(a.id),
                candidate=job.candidate,
                **verdict.model_dump(exclude_none=True),
            ),
            trusted=False,
            evidence_id=str(proof.id),
        )
        r.spend = r.spend | dict(sandbox_ms=r.spend.get("sandbox_ms", 0) + duration, stalled=0)
        a.finished = now()
        a.status = (
            "SUCCEEDED"
            if status in ("FAILED", "PASSED", "REPRODUCED", "NOT_REPRODUCED")
            else "FAILED"
            if status == "INSUFFICIENT_VERIFICATION"
            else status
        )
        await event(
            u,
            r,
            "ACTION_RESULT",
            name=tool(a),
            action=str(a.id),
            status=a.status,
            observation=a.observation,
            duration_ms=duration,
        )
        if a.status != "SUCCEEDED" or status == "NOT_REPRODUCED":
            await end(
                u,
                r,
                "HANDOFF_REQUIRED",
                status,
                next_step="Resolve execution or reproduction blocker before further repair",
                verified_resolution=False,
            )
