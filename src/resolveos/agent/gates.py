"""Deterministic decision gates evaluate persisted observations only."""

import re
from datetime import datetime, time
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.memory.contracts import Kind, Proposal, digest
from resolveos.memory.investigation import dispute, question
from resolveos.memory.sources import Query
from resolveos.persistence.issues import fetch

from .contracts import Ask, Classify, ConflictProposal, Decision, Finish, Plan, Reflection, Review
from .models import Action, Interrupt, Payload, Run
from .service import end, event, now
from .tools import Scope


def references(ids: list[UUID], rows: list[Action]) -> list[Action]:
    allowed = {x.id: x for x in rows if x.status == "SUCCEEDED" and x.finished}
    if any(i not in allowed for i in ids):
        raise Failure(422, "invalid_evidence")
    return [allowed[i] for i in dict.fromkeys(ids)]


def tool(a: Action) -> str:
    return str((a.decision or {}).get("action", {}).get("tool", ""))


def policy_match(register: Payload, preview: Payload) -> bool:
    """Recompute the expected decision from an independent, effective register entry."""
    try:
        observed = preview["data"]
        instant = datetime.fromisoformat(preview["scope"]["at"])
        valid = [
            p
            for p in register["data"]
            if p["code"] == "OUTBOUND"
            and p["approved"] is True
            and datetime.fromisoformat(p["effective_at"]) <= instant
        ]
        policy = max(valid, key=lambda p: (datetime.fromisoformat(p["effective_at"]), p["version"]))
        zone = ZoneInfo(policy["timezone"])
        local = instant.astimezone(zone)
        expected = (
            time.fromisoformat(policy["opens"])
            <= local.time()
            < time.fromisoformat(policy["closes"])
        )
        if (
            not isinstance(observed["allowed"], bool)
            or datetime.fromisoformat(observed["local_time"]) != instant
        ):
            raise ValueError
        matches = (
            policy["id"] == observed["policy_id"]
            and policy["version"] == observed["version"]
            and observed["timezone"] == policy["timezone"]
            and expected == observed["allowed"]
        )
        if matches and expected:
            raise Failure(422, "no_restriction")
        return matches
    except (ValueError, TypeError, KeyError, ZoneInfoNotFoundError):
        raise Failure(422, "policy_incomplete") from None


async def reconcile(c: Scope, sources: dict[str, Payload]) -> Payload:
    """Compare like-for-like observations using an effective, reviewed business definition."""
    totals = sources.get("dashboard")
    details = sources.get("audit") or sources.get("breakdown")
    if not totals or not details:
        raise Failure(422, "insufficient_evidence")
    if totals["scope"] != details["scope"]:
        raise Failure(422, "different_scope")
    policies = [
        h
        for h in sources.get("archive", {}).get("hits", [])
        if h.get("category") == "policy" and h.get("active") and h.get("parent")
    ]
    for hit in policies:
        doc = await c.memory.archive.original(UUID(hit["parent"]))
        if doc.origin != "business_docs/operations.md" or doc.issue_id:
            continue
        # Check that this exact reviewed revision is still effective.
        current = await c.memory.search(
            Query(tier="archive", mode="exact", query=str(hit["id"]), policy=True, limit=1)
        )
        if not current.hits or current.hits[0].parent != doc.id:
            continue
        basis = re.search(r"A collection is a ([A-Z]+) payment", doc.body)
        if not basis:
            continue
        try:
            status = basis.group(1)
            rows = details["data"]
            if not isinstance(rows, list) or any(
                not isinstance(row.get("status"), str) for row in rows
            ):
                raise ValueError
            metric = "total_minor" if details is sources.get("audit") else "amount_minor"
            key = "transactions" if metric == "total_minor" else "count"
            selected = [row for row in rows if row["status"] == status]
            expected = (sum(row[metric] for row in selected), sum(row[key] for row in selected))
            observed = (totals["data"]["amount_minor"], totals["data"]["count"])
            if not all(type(v) is int for v in (*expected, *observed)):
                raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError):
            raise Failure(422, "invalid_observation") from None
        if expected == observed:
            raise Failure(422, "no_discrepancy")
        return {
            "definition": str(doc.id),
            "basis": status,
            "expected": expected,
            "observed": observed,
        }
    raise Failure(422, "missing_definition")


async def classify(c: Scope, r: Run, d: Decision, x: Classify, refs: list[Action]) -> Payload:
    u = c.unit
    issue = await fetch(u.db, u.access, u.issue)
    source_actions = {tool(a): a for a in refs if tool(a) and not a.observation.get("truncated")}
    sources = {name: a.observation["data"] for name, a in source_actions.items()}
    comparison: Payload = {}
    supported = x.certainty == "EVIDENCE_SUPPORTED"
    if x.disposition in ("INTENTIONAL_POLICY_RESTRICTION", "POLICY_MISMATCH"):
        if not {"policies", "eligibility"} <= sources.keys():
            raise Failure(422, "missing_policy")
        match = policy_match(sources["policies"], sources["eligibility"])
        if (
            (not match and x.label != "BUG")
            or match != (x.disposition == "INTENTIONAL_POLICY_RESTRICTION")
            or (match and x.label != "CONFIGURATION_OR_OPERATIONAL")
        ):
            raise Failure(422, "policy_contradiction")
    if x.label == "DUPLICATE" or x.disposition == "POTENTIAL_DUPLICATE":
        candidates = sources.get("duplicates", {}).get("candidates", [])
        if not candidates or x.label != "DUPLICATE":
            raise Failure(422, "missing_duplicate")
        # Similarity alone can never commit a duplicate.
        if supported:
            raise Failure(422, "duplicate_review_required")
    if supported:
        if x.contradicts or x.label == "UNKNOWN":
            raise Failure(422, "needs_review")
        if x.label == "BUG" and x.disposition != "POLICY_MISMATCH":
            comparison = await reconcile(c, sources)
        elif x.disposition == "INVESTIGATE" and not {"issue", "conversation"}.intersection(sources):
            raise Failure(422, "insufficient_evidence")
    previous = r.disposition.get("label", issue.classification)
    commit = supported and "write" in c.allowed()
    # Keep the model's complete proposal in the journal. Mark as support only
    # observations actually consumed by the applicable deterministic gate.
    used: set[str] | None = None
    if supported and x.disposition in ("INTENTIONAL_POLICY_RESTRICTION", "POLICY_MISMATCH"):
        used = {"policies", "eligibility"}
    elif supported and comparison:
        used = {"dashboard", "archive", "audit" if "audit" in sources else "breakdown"}
    elif supported and x.disposition == "INVESTIGATE":
        used = {"issue", "conversation"}
    support = [
        str(a.id)
        for a in refs
        if used is None or (tool(a) in used and source_actions.get(tool(a)) is a)
    ]
    result = x.model_dump(mode="json") | dict(
        previous=previous,
        committed=commit,
        comparison=comparison,
        reason=d.summary,
        evidence=support,
        context=[str(a.id) for a in refs if str(a.id) not in support],
    )
    if commit:
        issue.classification = x.label
    r.disposition = result
    await event(u, r, "CLASSIFICATION", **result)
    return result


def normal(s: str) -> str:
    return " ".join(re.findall(r"\w+", s.casefold()))


def repeats(first: str, second: str) -> bool:
    """Catch wording-only repeats while retaining dates, negation and subject words."""
    one, two = normal(first), normal(second)
    if one == two:
        return True
    framing = set(
        "a an the please can could would you tell me specify provide clarify which what is are like want to do specific".split()
    )
    left = [w for w in one.split() if w not in framing]
    right = [w for w in two.split() if w not in framing]
    return len(left) >= 4 and left == right


async def pause(
    c: Scope, r: Run, a: Action, x: Ask | Review, *, patch_binding: str | None = None
) -> Payload:
    u = c.unit
    issue = await fetch(u.db, u.access, u.issue)
    qid = None
    if isinstance(x, Ask):
        if not x.human_only or not normal(x.question):
            raise Failure(422, "investigate_first")
        rows = await u.db.scalars(
            select(Interrupt)
            .where(
                Interrupt.organization_id == u.org,
                Interrupt.issue_id == u.issue,
                Interrupt.category == "CLARIFICATION",
                Interrupt.status.in_(["ANSWER", "PARTIAL", "PENDING"]),
            )
            .order_by(Interrupt.created_at.desc())
            .limit(100)
        )
        for row in rows:
            if normal(x.question) == normal(row.prompt) or (
                row.status != "PARTIAL" and (row.key == x.key or repeats(x.question, row.prompt))
            ):
                raise Failure(409, "redundant_question")
        # A prior human question followed by a substantive reply can predate
        # the first run. Ask the planner to inspect that pair before rephrasing.
        recent = (await c.memory.search(Query(mode="recent", source="message", limit=8))).hits
        for answer, previous in zip(recent, recent[1:], strict=False):
            if (
                previous.actor != answer.actor
                and previous.body.rstrip().endswith("?")
                and not answer.body.rstrip().endswith("?")
                and len(normal(answer.body).split()) >= 4
                and repeats(x.question, previous.body)
            ):
                raise Failure(409, "review_previous_reply")
        if "memory" in c.allowed():
            known = await c.memory.core.read()
            if any(
                v.kind == Kind.QUESTION and v.answer_id and normal(v.body) == normal(x.question)
                for v in known.records
            ):
                raise Failure(409, "already_answered")
            related = await c.memory.search(
                Query(
                    query=x.question, mode="semantic", tier="recall", category="question", limit=3
                )
            )
            candidates = [str(h.id) for h in related.hits if (h.similarity or 0) > 0.8]
            if candidates:
                await event(u, r, "RELATED_QUESTIONS", refs=candidates)
        qid = await question(u, x.question)
        key, prompt, category = x.key, x.question, "CLARIFICATION"
        r.status = "WAITING_FOR_INPUT"
    else:
        if "write" not in c.allowed():
            raise Failure(403, "permission_denied")
        key, prompt, category = "review", x.proposal, x.category
        r.status = "WAITING_FOR_REVIEW"
    version = await u.version()
    binding = patch_binding or digest(f"{a.id}/{issue.version}/{version}/{x.model_dump_json()}")
    if patch_binding:
        category = "PATCH"
    r.waiting_since = now()
    item = await u.insert(
        Interrupt(
            **u.keys,
            run_id=r.id,
            action_id=a.id,
            category=category,
            prompt=prompt,
            key=key,
            question_id=qid,
            version=issue.version,
            memory_version=version,
            binding=binding,
        )
    )
    await event(u, r, "ASSISTANT_MESSAGE", interrupt=str(item.id), category=category, text=prompt)
    return {"interrupt": str(item.id), "question": str(qid) if qid else None}


async def apply(c: Scope, r: Run, a: Action, d: Decision, rows: list[Action]) -> Payload:
    u = c.unit
    x = d.action
    refs = references(d.evidence, rows)
    if isinstance(x, Plan):
        r.plan = x.model_dump(mode="json") | dict(revision=r.plan.get("revision", 0) + 1)
        await event(u, r, "PLAN_UPDATED", plan=r.plan)
        return r.plan
    if isinstance(x, (Ask, Review)):
        return await pause(c, r, a, x)
    if isinstance(x, Classify):
        references(x.contradicts, rows)
        return await classify(c, r, d, x, refs)
    if isinstance(x, ConflictProposal):
        if "write" not in c.allowed():
            raise Failure(403, "permission_denied")
        messages = {
            m["id"]
            for row in refs
            if tool(row) == "conversation"
            for m in row.observation.get("data", {}).get("messages", [])
        }
        if not {str(x.first), str(x.second)} <= messages:
            raise Failure(422, "missing_statements")
        if x.relation in ("contradiction", "unclear"):
            ref = await dispute(u, x.first, x.second, x.scope)
            return {
                "conflict": str(ref),
                **await pause(
                    c, r, a, Review(kind="REQUEST_REVIEW", category="CONFLICT", proposal=x.scope)
                ),
            }
        return {"relation": x.relation}
    if isinstance(x, Reflection):
        target = next((item for item in rows if item.id == x.failed_action and item.finished), None)
        feedback = (
            target.observation.get("data", {})
            if target and tool(target) == "verify_candidate"
            else {}
        )
        if not target or (
            target.status == "SUCCEEDED"
            and tool(target) != "reject"
            and feedback.get("outcome") != "FAILED"
        ):
            raise Failure(422, "missing_feedback")
        if "write" not in c.allowed():
            raise Failure(403, "permission_denied")
        body = f"{target.id} {target.status} {target.observation.get('error', '')}. {x.lesson} Alternative: {x.alternative}"
        if feedback:
            body += (
                f" Remaining {feedback.get('remaining')}, regressions {feedback.get('regressions')}"
            )
        record = await c.memory.core.propose(Proposal(kind=Kind.REFLECTION, body=body))
        await event(u, r, "REFLECTION", record=str(record.id), trigger=str(target.id))
        return {"reflection": str(record.id)}
    if isinstance(x, Finish):
        if re.search(
            r"(?i)\b(tests? (?:have )?passed|patch (?:has )?failed|(?:bug|issue) (?:is |was )?(?:fixed|resolved|closed)|verified resolution)\b",
            d.summary + " " + x.next_step,
        ):
            raise Failure(422, "unverified_resolution")
        if x.kind != "ESCALATE" and not any(
            tool(row)
            and not row.observation.get("truncated")
            and tool(row) not in {"note", "reject"}
            for row in refs
        ):
            raise Failure(422, "missing_evidence")
        if (
            any(
                row.observation.get("data", {}).get("outcome") == "INFRASTRUCTURE_ERROR"
                for row in refs
            )
            and x.kind == "RESPOND"
        ):
            raise Failure(422, "infrastructure_blocked")
        status = {"ESCALATE": "ESCALATED", "HANDOFF": "HANDOFF_REQUIRED", "RESPOND": "COMPLETED"}[
            x.kind
        ]
        await end(
            u,
            r,
            status,
            x.kind,
            proposal=d.summary,
            next_step=x.next_step,
            destination=x.destination,
            verified_resolution=False,
            evidence=[str(row.id) for row in refs],
        )
        return r.conclusion
    raise Failure(422, "invalid_decision")
