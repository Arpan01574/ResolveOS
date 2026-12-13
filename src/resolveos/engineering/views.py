"""Scope progress for business users and detailed handoffs for engineering."""

from uuid import UUID

from sqlalchemy import select

from resolveos.agent.gates import tool
from resolveos.agent.models import Run
from resolveos.agent.service import actions, pending
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.store import Store

from .models import Attempt, Details, Investigation, Publication, Verification
from .registry import entries
from .review import evidence


async def inspect_run(store: Store, rid: UUID, attempt: UUID | None = None) -> Details:
    async with store.transaction("engineering_status") as u:
        i = await u.db.scalar(
            select(Investigation).where(
                Investigation.organization_id == u.org,
                Investigation.issue_id == u.issue,
                Investigation.run_id == rid,
            )
        )
        r = await u.db.scalar(
            select(Run).where(Run.id == rid, Run.issue_id == u.issue, Run.organization_id == u.org)
        )
        if not r or not i:
            raise Failure(404, "not_found")
        view = dict(run=str(rid), status=r.status, closed=False)
        if u.access.role not in (Role.ENGINEER, Role.ADMIN):
            if attempt:
                raise Failure(403, "forbidden")
            return view
        attempts = await entries(u, i, Attempt)
        proofs = await entries(u, i, Verification)
        pubs = await entries(u, i, Publication)
        valid = False
        if proofs and proofs[-1].status == "PASSED":
            try:
                await evidence(u, r, i)
                valid = True
            except Failure:
                pass

        def describe(x: Attempt) -> Details:
            v = next((y for y in proofs if y.attempt_id == x.id), None)
            return dict(
                id=str(x.id),
                number=x.number,
                candidate=x.candidate,
                patch=x.patch,
                workspace=str(x.workspace),
                verified=valid and x == attempts[-1],
                outcome=v.status if v else "UNVERIFIED",
            )

        if attempt:
            for x in attempts:
                if x.id == attempt:
                    return describe(x) | dict(
                        diff=x.diff,
                        proposal=x.proposal,
                        verification=next((v.report for v in proofs if v.attempt_id == x.id), None),
                    )
            raise Failure(404, "not_found")
        rows = await actions(u, r)
        interrupt = await pending(u, r)
        escalation = None
        if r.status in {"ESCALATED", "BUDGET_EXHAUSTED", "FAILED"}:
            # The transferable summary excludes free text, raw diagnostics and source.
            # Staff can inspect the detailed observations in this same authorized view.
            hypothesis = next(
                (x for x in reversed(rows) if tool(x) == "hypothesis" and x.status == "SUCCEEDED"),
                None,
            )
            escalation = dict(
                reason=r.conclusion.get("reason", r.status),
                scope=i.objective.get("profile"),
                run=str(r.id),
                baseline=i.baseline,
                hypothesis=str(hypothesis.id) if hypothesis else None,
                evidence=(hypothesis.decision or {}).get("evidence", []) if hypothesis else [],
                checks=[
                    dict(receipt=str(p.id), outcome=p.status, candidate=p.candidate) for p in proofs
                ],
                uncertainty="Independent acceptance outstanding"
                if valid
                else "No verified repair for this scope",
                next_step="Review the latest evidence and blocker before authorizing further work",
            )
        return view | dict(
            escalation=escalation,
            repository=i.repository,
            provider_profile=r.model,
            independent_approver=r.model == "fixture" or u.actor != r.actor_id,
            baseline=i.baseline,
            investigation=str(i.id),
            problem=r.objective,
            objective=i.objective,
            classification=r.disposition,
            findings=[
                dict(
                    id=str(x.id),
                    tool=tool(x),
                    evidence=(x.decision or {}).get("evidence", []),
                    summary=(x.decision or {}).get("summary"),
                    reflection=(x.decision or {}).get("action")
                    if (x.decision or {}).get("action", {}).get("kind") == "REFLECT"
                    else None,
                    data=x.observation.get("data"),
                )
                for x in rows
                if tool(x)
                in {"hypothesis", "localize", "archive", "policies", "audit", "dashboard", "logs"}
                or (x.decision or {}).get("action", {}).get("kind") == "REFLECT"
            ],
            attempts=[describe(x) for x in attempts],
            receipts=[
                dict(
                    id=str(v.id),
                    outcome=v.status,
                    attempt=str(v.attempt_id) if v.attempt_id else None,
                    **v.report,
                )
                for v in proofs
            ],
            pending=dict(id=str(interrupt.id), binding=interrupt.binding, prompt=interrupt.prompt)
            if interrupt
            else None,
            publication=dict(
                status=pubs[-1].status, review=pubs[-1].review, outcome=pubs[-1].outcome
            )
            if pubs
            else None,
            blockers=[
                dict(action=str(x.id), status=x.status, error=x.observation.get("error"))
                for x in rows
                if x.status != "SUCCEEDED"
            ],
            handoff=r.conclusion,
            spend=r.spend,
            limits=r.limits,
            next_step="Inspect patch review and approval"
            if valid
            else "Check prerequisites and reproduce on a clean registered snapshot with the selected protected profile",
        )
