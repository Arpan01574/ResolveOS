"""Bind one interrupt to one immutable change, receipt and publication destination."""

import json
import re
from uuid import UUID

from sqlalchemy import select

from resolveos.agent.contracts import Review
from resolveos.agent.gates import pause
from resolveos.agent.models import Action, Interrupt, Run
from resolveos.agent.routing import PRIMARY, PROFILE, SAFETY, SECONDARY
from resolveos.agent.service import actions
from resolveos.agent.tools import Scope
from resolveos.core.errors import Failure
from resolveos.memory.contracts import digest, safe
from resolveos.memory.store import Unit
from resolveos.persistence.issues import fetch

from .candidate import checked
from .contracts import ReviewReport
from .models import Attempt, Details, Investigation, Publication, Verification
from .registry import approved, entries
from .target import destination
from .verification import verify_stored


def fingerprint(value: Details) -> str:
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")))


def review_sources(packet: Details) -> Details:
    return {
        f"s{index}": {"action": ref, "observation": packet["evidence"][ref]}
        for index, ref in enumerate(sorted(packet["evidence"]), 1)
    }


def check_binding(report: ReviewReport, packet: Details) -> None:
    if report.candidate_digest != packet["candidate_digest"]:
        raise Failure(422, "review_digest_mismatch")
    if report.verification != packet["verification"]:
        raise Failure(422, "review_verification_mismatch")
    if report.supporting.keys() != review_sources(packet).keys():
        raise Failure(422, "invalid_review_citations")


def excerpt(row: Action, line: int) -> str:
    """Keep the actual source near the cited line ahead of index metadata."""
    data = row.observation.get("data", {})
    if (row.decision or {}).get("action", {}).get("tool") == "inspect_symbol" and data.get(
        "source"
    ):
        lines = data["source"].splitlines()
        start = max(0, min(len(lines) - 1, line - data["first"]) - 2)
        return (
            f"{data['symbol']} from line {data['first'] + start} (excerpt)\n"
            + "\n".join(lines[start:])
        )[:420]
    return str(data)[:420]


async def evidence(u: Unit, r: Run, i: Investigation) -> tuple[Attempt, Verification, Details]:
    approved(u, i.baseline)
    attempts = await entries(u, i, Attempt)
    receipts = await entries(u, i, Verification)
    if not attempts or len(receipts) < 2:
        raise Failure(409, "verification_required")
    last = attempts[-1]
    baseline, proof = receipts[0], receipts[-1]
    if baseline.attempt_id or proof.attempt_id != last.id or proof.status != "PASSED":
        raise Failure(409, "verification_required")
    verify_stored(i, proof, last, verify_stored(i, baseline, None))
    issue = await fetch(u.db, u.access, u.issue)
    if last.proposal["version"] != issue.version:
        raise Failure(409, "stale_issue")
    if r.disposition.get("disposition") == "INTENTIONAL_POLICY_RESTRICTION":
        raise Failure(409, "policy_review_required")
    refs = last.proposal["evidence"]
    from resolveos.agent.source_evidence import linked_sources

    rows = await actions(u, r) + await linked_sources(u, r, i.baseline)
    if not set(refs).issubset({str(row.id) for row in rows}):
        raise Failure(409, "changed_evidence")
    packet = dict(
        problem=r.objective,
        specification=i.objective,
        hypothesis=last.proposal["hypothesis"],
        evidence={
            str(x.id): excerpt(x, last.proposal["hypothesis"]["line"])
            for x in rows
            if str(x.id) in refs
        },
        risk=last.proposal["change"]["risk"],
        candidate_digest=last.candidate,
        baseline=i.baseline,
        patch=last.patch,
        diff=last.diff,
        verification=str(proof.id),
        checks=proof.report["assessment"],
    )
    safe(json.dumps(packet))
    return last, proof, packet


def public(text: str) -> str:
    if re.search(r"[@<>\[\]`#]|://|[\r\n]|\d{7,}", safe(text)):
        raise Failure(422, "review_public_summary")
    return text


def preview(i: Investigation, a: Attempt, v: Verification) -> Details:
    ws = checked(i, a)
    changed = sorted(k for k in ws.files if ws.files[k] != ws.baseline[k])
    checks = v.report["assessment"]
    summary = public(a.proposal["change"]["rationale"])
    content = f"""## Problem
{public(i.objective["observed"])}. Expected {public(i.objective["expected"])}.
## Root cause
{public(a.proposal["hypothesis"]["cause"])}
## Changes
{summary}
{", ".join(changed)}
## Verification
Protected synthetic run. {len(checks["fail_to_pass"])} failing checks recovered and {len(checks["pass_to_pass"])} passing checks preserved.
## Limitations
{public(a.proposal["change"]["risk"])}. Coverage limited to the selected profile.
## Review
Human review required. No merge or deployment authority.
ResolveOS issue {i.issue_id}, attempt {a.id}."""
    return dict(
        title=f"CollectCRM repair {str(i.issue_id)[:8]} — {summary[:100]}",
        body=content,
        changed=changed,
    )


async def material(u: Unit, r: Run, i: Investigation) -> tuple[Attempt, Verification, Details]:
    last, proof, packet = await evidence(u, r, i)
    target = destination().target(i.organization_id, i.issue_id, last.id)
    return (
        last,
        proof,
        dict(
            packet=packet,
            destination=target,
            preview=preview(i, last, proof),
            run=str(r.id),
            actor=str(r.actor_id),
            version=last.proposal["version"],
            memory=await u.version(),
        ),
    )


async def request(c: Scope, r: Run, a: Action, i: Investigation) -> Details:
    u = c.unit
    last, proof, value = await material(u, r, i)
    checks = a.usage.get("checks", {})
    report = ReviewReport.model_validate(checks.get("patch_review", {}))
    check_binding(report, value["packet"])
    if (
        not report.acceptable
        or report.candidate_digest != last.candidate
        or checks.get("reviewer") != SECONDARY
        or checks.get("packet") != fingerprint(value["packet"])
        or checks.get("safety_by") != SAFETY
    ):
        raise Failure(409, "independent_review_outstanding")
    if r.model == PROFILE and last.proposal["model"] != PRIMARY:
        raise Failure(409, "independent_reviewer_required")
    if r.model != PROFILE and value["destination"]["mode"] == "publish":
        raise Failure(403, "fixture_only")
    binding = fingerprint(value)
    response = await pause(
        c,
        r,
        a,
        Review(
            kind="REQUEST_REVIEW",
            category="ACTION",
            proposal=f"Review {last.candidate} for {value['destination']['mode']} only. Inspect the attached diff, evidence and target. No merge or deploy.",
        ),
        patch_binding=binding,
    )
    await u.insert(
        Publication(
            **u.keys,
            investigation_id=i.id,
            attempt_id=last.id,
            verification_id=proof.id,
            interrupt_id=UUID(response["interrupt"]),
            binding=binding,
            target=value["destination"],
            review=dict(material=value, independent=report.model_dump(), model=SECONDARY),
            status="PENDING",
        )
    )
    return response


async def confirm(u: Unit, r: Run, p: Interrupt, choice: str) -> bool:
    i = await u.db.scalar(
        select(Investigation).where(
            Investigation.organization_id == u.org,
            Investigation.issue_id == u.issue,
            Investigation.run_id == r.id,
        )
    )
    if not i:
        raise Failure(404, "not_found")
    pub = next((x for x in await entries(u, i, Publication) if x.interrupt_id == p.id), None)
    if not pub or pub.binding != p.binding or pub.status != "PENDING":
        raise Failure(409, "review_mismatch")
    if choice == "APPROVE":
        if r.model != "fixture" and u.actor == r.actor_id:
            raise Failure(403, "independent_human_required")
        try:
            _, _, data = await material(u, r, i)
            if fingerprint(data) != p.binding or pub.review["material"] != data:
                raise Failure(409, "stale_review")
        except Failure:
            pub.status = "STALE"
            return False
    pub.status = choice
    pub.outcome = dict(reviewer=str(u.actor))
    return True
