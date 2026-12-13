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
from resolveos.persistence.models import Message

from .clarifications import (
    answered_or_unavailable,
    answered_paraphrase,
    linked_answers,
    normal,
    repeats,
    settled,
    supplied_count,
    supplied_period,
    unavailable_repeat,
)
from .contracts import Ask, Classify, ConflictProposal, Decision, Finish, Plan, Reflection, Review
from .models import Action, Interrupt, Payload, Run
from .policy import destination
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
            "scope": totals["scope"],
            "expected": expected,
            "observed": observed,
        }
    raise Failure(422, "missing_definition")


def productivity_mismatch(report: Payload) -> Payload:
    values = report.get("data")
    if (
        not isinstance(values, dict)
        or not report.get("scope")
        or any(
            type(values.get(name)) is not int or values[name] < 0
            for name in ("attempted", "connected", "denied")
        )
    ):
        raise Failure(422, "invalid_observation")
    # Each count is a subset of the very same attempts. Never compare across windows.
    for field in ("connected", "denied"):
        if values[field] > values["attempted"]:
            return dict(
                scope=report["scope"],
                metric=field,
                maximum=values["attempted"],
                observed=values[field],
            )
    raise Failure(422, "no_discrepancy")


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
    product_change = x.label in {"NEW_FEATURE", "ENHANCEMENT"}
    capabilities = {
        "repo_search",
        "repo_read",
        "productivity",
        "dashboard",
        "eligibility",
        "policies",
    }
    if sources.get("archive", {}).get("hits"):
        capabilities.add("archive")
    if supported:
        if x.contradicts or x.label == "UNKNOWN":
            raise Failure(422, "needs_review")
        if product_change and "write" in c.allowed() and not capabilities.intersection(sources):
            raise Failure(422, "investigate_capabilities")
        if x.label == "BUG" and x.disposition != "POLICY_MISMATCH":
            if (
                "productivity" in sources
                and not {"dashboard", "audit", "breakdown", "eligibility", "policies"}.intersection(
                    sources
                )
                and {"issue", "conversation"}.intersection(sources)
            ):
                comparison = productivity_mismatch(sources["productivity"])
            else:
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
    elif supported and comparison.get("metric"):
        used = {"issue", "conversation", "productivity"}
    elif supported and comparison:
        used = {"dashboard", "archive", "audit" if "audit" in sources else "breakdown"}
    elif supported and x.disposition == "INVESTIGATE":
        used = {"issue", "conversation"}
        if product_change:
            used.update(capabilities)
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


async def later_messages(c: Scope, sequence: int) -> list[str]:
    # Memory hit IDs identify records. Use conversation sequence numbers so
    # the answer itself cannot look like a later correction.
    u = c.unit
    rows = await u.db.scalars(
        u.scoped(Message)
        .where(Message.sequence_number > sequence)
        .order_by(Message.sequence_number)
        .limit(101)
    )
    messages = [m.content for m in rows]
    return messages if len(messages) <= 100 else ["uncertain"]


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
        bound_rows = list(rows)
        recent = (await c.memory.search(Query(mode="recent", source="message", limit=8))).hits
        answers = await linked_answers(u, bound_rows)
        for row in bound_rows:
            same = repeats(x.question, row.prompt)
            if same and row.status == "PENDING":
                raise Failure(409, "redundant_question")
            answer = answers.get(str(row.reply_id))
            if row.status != "ANSWER" or not answer or answer["truncated"]:
                continue
            reply = answer["response"]
            unavailable = unavailable_repeat(row.prompt, x.question, reply) or answered_paraphrase(
                row.prompt, x.question, reply
            )
            if not same and not unavailable:
                continue
            later = await later_messages(c, answer["sequence"])
            if (unavailable and not later) or (
                same and answered_or_unavailable(row.prompt, reply, later)
            ):
                raise Failure(409, "redundant_question")
        if supplied_count(x.question, r.objective, (m.body for m in recent)):
            raise Failure(409, "review_previous_reply")
        if supplied_period(x.question, r.objective) and settled(
            x.question, r.objective, [m.body for m in recent]
        ):
            raise Failure(409, "review_previous_reply")
        for index, (message, previous) in enumerate(zip(recent, recent[1:], strict=False)):
            if (
                previous.actor != message.actor
                and previous.body.rstrip().endswith("?")
                and str(message.id) not in answers
                and repeats(x.question, previous.body)
                and settled(previous.body, message.body, [m.body for m in recent[:index]])
            ):
                raise Failure(409, "review_previous_reply")
        if "memory" in c.allowed():
            known = await c.memory.core.read()
            if any(
                v.kind == Kind.QUESTION
                and v.answer_id
                and v.id not in {i.question_id for i in bound_rows}
                and normal(v.body) == normal(x.question)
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
    for source in refs:
        if tool(source) == "archive":
            from resolveos.flow.history import current

            if not await current(u, source.observation.get("data", {}).get("hits", [])):
                raise Failure(409, "history_inactive")
    if isinstance(x, Plan):
        r.plan = x.model_dump(mode="json") | dict(revision=r.plan.get("revision", 0) + 1)
        await event(u, r, "PLAN_UPDATED", plan=r.plan)
        return r.plan
    if isinstance(x, (Ask, Review)):
        return await pause(c, r, a, x)
    if isinstance(x, Classify):
        from .contracts import check_claim

        references(x.contradicts, rows)
        check_claim(d)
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
        if (
            x.kind == "ESCALATE"
            and not refs
            and re.search(
                r"(?i)\bno (?:further |additional )?(?:action|investigation|follow[- ]?up|verification) (?:is )?(?:required|necessary|needed)\s*(?:[.!;,]|$)",
                d.summary + " " + x.next_step,
            )
        ):
            raise Failure(422, "unverified_resolution")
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
        if (
            x.kind == "HANDOFF"
            and x.destination in {"product", "engineering"}
            and not {"product", "repair"}.intersection(r.capabilities)
        ):
            from resolveos.flow.core import case

            from .intake import stamp

            dispatch = await stamp(c.unit, r.id)
            if (
                dispatch
                and dispatch.detail.get("generation")
                and dispatch.detail["stage"] in {"investigation", "recovery"}
            ) or (r.disposition.get("committed") and await case(c.unit)):
                issue = await fetch(c.unit.db, c.unit.access, c.unit.issue)
                if (
                    not r.disposition.get("committed")
                    or not r.disposition.get("evidence")
                    or r.disposition["label"] != issue.classification
                    or destination(issue.classification) != x.destination
                    or not set(r.disposition["evidence"]).intersection(str(row.id) for row in refs)
                ):
                    raise Failure(422, "incompatible_handoff")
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
