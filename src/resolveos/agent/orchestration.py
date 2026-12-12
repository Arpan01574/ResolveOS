"""Groq implementation of the ResolveCore provider contract. No tool execution here."""

import json
import re
from collections.abc import Awaitable, Callable
from time import monotonic
from typing import Any
from uuid import UUID

from resolveos.core.errors import Failure
from resolveos.engineering.intelligence import INSTRUCTIONS, engineering_input, independent
from resolveos.memory.contracts import digest

from .contracts import Call, Classify, Decision
from .dispatch import Session, encode
from .gateway import Capabilities, Config, Reply, Request, validate
from .groq import wire_schema
from .prompt import SYSTEM
from .routing import PROFILE, ROUTINE, SAFETY, SECONDARY, Task, select
from .screening import Screen, assess, high_risk, mandatory, observations, verify

LOOKUP = """For pure information retrieval, use the most relevant authorized read operation.
When its result answers the question, RESPOND to requester with the answer in summary,
the observation ID in evidence and a concise next_step. No reclassification is needed for a lookup."""


def product_tools(data: dict[str, Any]) -> dict[str, Any]:
    """Keep product, policy and evidence tools. Add detailed diagnostics when relevant."""
    u = data["untrusted"]
    topic = encode(
        [u["objective"], u.get("human"), u.get("plan"), u.get("product"), u.get("messages")]
    )
    if re.search(
        r"code|source|repository|symbol|file|audit|logs?|diagnos|trace|technical", topic, re.I
    ) or any(row["status"] != "SUCCEEDED" for row in u["recent"]):
        return data
    # No additional authority is granted by either branch. Keep metadata and policy discovery.
    hidden = {"repo_files", "repo_search", "repo_read", "logs", "audit"}
    if u["product"].get("number"):
        # After discovery, request a specific section or its contract instead of
        # advertising the entire diagnostic and general memory mutation registry.
        focused = {
            "product_inspect",
            "product_edit",
            "conversation",
            "conflicts",
            "evidence",
            "policies",
            "archive",
            "flow_status",
            "questions",
        }
        if u["product"].get("state") == "APPROVED":
            focused.add("ticket_plan")
        if u["product"].get("state") == "REVIEWABLE":
            focused.add("product_review")
        tools = [t for t in data["tools"] if t["name"] in focused]
    else:
        hidden.update({"ticket_plan", "product_review"})
        tools = [tool for tool in data["tools"] if tool["name"] not in hidden]
    used = {tool["parameters"] for tool in tools}
    return data | {
        "tools": tools,
        "schemas": {key: value for key, value in data["schemas"].items() if key in used},
    }


def compact(data: dict[str, Any]) -> dict[str, Any]:
    """Narrow the visible registry by subject. Never add a capability."""
    u = data["untrusted"]
    for row in u["recent"]:
        action = (row.get("decision") or {}).get("action", {})
        if action.get("tool") in {"archive", "recall"}:
            obs = row["observation"]
            result = obs.get("data", {})
            if "hits" in result:
                # Keep all text, dates, scope, IDs, authority and truncation signals.
                hits = [
                    {
                        k: v
                        for k, v in hit.items()
                        if v is not None
                        and not (
                            k in {"lexical", "semantic", "exact", "score", "similarity"}
                            and isinstance(v, (int, float))
                        )
                    }
                    for hit in result["hits"]
                ]
                row["observation"] = obs | {"data": result | {"hits": hits}}
    if "product" in u:
        return product_tools(data)
    if "engineering" in u:
        return engineering_input(data)
    names = {
        "issue",
        "conversation",
        "archive",
        "recall",
        "core",
        "questions",
        "evidence",
        "duplicates",
    }
    objective = " ".join(
        [u["objective"]] + [str(item.get("response")) for item in u.get("human", [])]
    ).casefold()
    for words, group in (
        (r"call|restriction|policy|policies|dial|block", {"policies", "eligibility", "logs"}),
        (
            r"dashboard|report|collection|payment|receipt|transaction|reconcil",
            {"dashboard", "breakdown", "audit", "logs"},
        ),
        (r"productiv|activity|efficien|agent", {"productivity"}),
        (
            r"conflict|dispute|histor|memory|note",
            {"classification_history", "conflicts", "rejected", "note", "reject", "page"},
        ),
        (
            r"source|code|repository|file",
            {"repo_search", "repo_read", "repo_metadata", "repo_files"},
        ),
    ):
        if re.search(words, objective):
            names.update(group)
    # An unknown topic or a failed attempt should not strand the planner.
    if re.search(r"\b(status|description|tracker)\b", objective) and len(names) == 8:
        names = {"issue", "conversation", "classification_history"}
    elif len(names) == 8 or any(row["status"] != "SUCCEEDED" for row in u["recent"]):
        return data
    visible = [entry for entry in data["tools"] if entry["name"] in names]
    used = {entry["parameters"] for entry in visible}
    return data | {
        "tools": visible,
        "schemas": {k: v for k, v in data["schemas"].items() if k in used},
    }


def engineering_route(data: dict[str, Any]) -> tuple[Task, str]:
    u = data["untrusted"]
    if any(t["name"] == "candidate" for t in data["tools"]):
        return Task.REPAIR, "primary_edit"
    if "review_packet" not in u and u["recent"]:
        last = u["recent"][-1]
        action = (last.get("decision") or {}).get("action", {})
        if (
            last["status"] != "SUCCEEDED"
            or action.get("kind") == "REFLECT"
            or action.get("tool") in {"inspect_symbol", "verify_candidate", "audit", "breakdown"}
        ):
            return Task.REASON, "engineering_analysis"
    return Task.SELECT, "engineering_selection"


def enforce(d: Decision, checks: dict[str, Any]) -> None:
    if checks.get("guard") != "passed" or checks.get("digest") != digest(d.model_dump_json()):
        raise Failure(403, "assessment_required")
    if mandatory(d) and (
        checks.get("verified_by") != SECONDARY
        or checks.get("proposer") == SECONDARY
        or set(checks.get("supporting", [])) != {str(k) for k in d.evidence}
        or not d.evidence
    ):
        raise Failure(403, "independent_verification_required")
    if high_risk(d) and checks.get("safety_by") != SAFETY:
        raise Failure(403, "safety_required")


class MultiModel:
    capabilities = Capabilities()

    def __init__(
        self,
        config: Config,
        organization: UUID,
        authorize: Callable[[UUID, UUID], Awaitable[None]] | None = None,
    ) -> None:
        self.config = config
        self.authorize = authorize
        self.org = organization
        self.screen = Screen(organization)

    async def generate(self, request: Request) -> Reply:
        key = self.config.require_groq(self.org)
        if request.model != PROFILE or not request.resolution:
            return Reply(error="resolution_required")
        s = Session(
            key,
            self.config.options,
            request.resolution,
            request.correlation,
            authorize=self.authorize,
            organization=self.org,
            context_window=self.config.context_window,
        )
        try:
            data = compact(json.loads(request.inputs))
            task, reason = select(data)
            engineering = "engineering" in data["untrusted"]
            product = "product" in data["untrusted"]
            guidance = SYSTEM + "\n" + LOOKUP
            if data["untrusted"].get("rechecked"):
                guidance += (
                    "\nA prior review stopped on response format. The rechecked reads are current "
                    "and can be cited. Use the prior reply. To compare reported metrics, retrieve "
                    "the effective business definition using archive with policy=true. Cite its "
                    "successful action ID alongside the comparable readings. Check that definition "
                    "against the actual observations before classifying. Cite each relevant successful "
                    "action. A committed classification needs a separate evidence-backed HANDOFF "
                    "to the appropriate specialist. Never assert a fix."
                )
            if product:
                from resolveos.product.operations import INSTRUCTIONS as product_instructions

                guidance = SYSTEM + "\n" + product_instructions
                context = data["untrusted"]
                if (
                    context["product"]["number"]
                    or context.get("human")
                    or len(context["recent"]) >= 2
                ):
                    task, reason = Task.REASON, "product_synthesis"
                else:
                    task, reason = Task.SELECT, "product_discovery"
            if engineering:
                task, reason = engineering_route(data)
            s.pace_until = monotonic() + max(0, request.timeout - s.options.timeout)
            await self.screen.context(s, data)
            sources = observations(data)
            allowed = {entry["name"] for entry in data["tools"]}
            schema = wire_schema(request)
            # In a narrowly scoped lookup there is no classification or mutation to perform.
            # Keep the complete validators for every applicable branch.
            lookup = (
                bool(allowed)
                and allowed <= {"issue", "conversation", "classification_history"}
                and bool(
                    re.search(
                        r"\b(status|description|tracker)\b", data["untrusted"]["objective"], re.I
                    )
                )
            )
            output = request.output
            picking = reason == "rechecked_lookup"
            if picking:
                # Gathering a missing source and classifying are distinct steps.
                guidance += "\nThis step selects a missing evidence tool, asks a necessary question, or escalates. Defer classification until the evidence is available."
                branches = schema["properties"]["action"]
                allowed_kinds = {"CALL_TOOL", "ASK_USER", "ESCALATE"}
                branches["anyOf"] = [
                    branch
                    for branch in branches["anyOf"]
                    if set(branch["properties"]["kind"]["enum"]) & allowed_kinds
                ]
                for branch in branches["anyOf"]:
                    kind = branch["properties"]["kind"]
                    kind["enum"] = [k for k in kind["enum"] if k in allowed_kinds]
            if lookup:
                action = schema["properties"]["action"]
                action["anyOf"] = [
                    branch
                    for branch in action["anyOf"]
                    if set(branch["properties"]["kind"]["enum"])
                    & {"CALL_TOOL", "ASK_USER", "RESPOND", "ESCALATE"}
                ]
                output = min(output, 400)
                if sources and reason == "synthesize_observation":
                    task, reason = Task.SUMMARY, "lookup_summary"
            if allowed:
                for branch in schema["properties"]["action"]["anyOf"]:
                    if "tool" in branch["properties"]:
                        branch["properties"]["tool"]["enum"] = sorted(allowed)

            def parse(text: str) -> Decision:
                d = validate(Reply(text=text))
                if not {str(k) for k in d.evidence} <= sources.keys():
                    raise Failure(422, "invalid_evidence")
                x = d.action
                if picking and x.kind not in allowed_kinds:
                    raise Failure(422, "invalid_decision")
                if lookup and x.kind not in {
                    "CALL_TOOL",
                    "ASK_USER",
                    "HANDOFF",
                    "ESCALATE",
                    "RESPOND",
                }:
                    raise Failure(422, "invalid_decision")
                if isinstance(x, Call) and x.tool not in allowed:
                    raise Failure(403, "permission_denied")
                if (
                    isinstance(x, Classify)
                    and (x.label == "UNKNOWN" or x.certainty == "NEEDS_REVIEW")
                    and s.options.targets(task)[0] == ROUTINE
                    and not any(e["model"] == ROUTINE for e in s.events)
                ):
                    raise Failure(422, "ambiguous_classification")
                return d

            model, d = await s.ask(
                task,
                reason,
                encode(data),
                INSTRUCTIONS if engineering else guidance,
                schema,
                output,
                parse,
            )
            s.checks.update(proposer=model, digest=digest(d.model_dump_json()))
            if isinstance(d.action, Call) and d.action.tool == "patch_review":
                await independent(s, data["untrusted"].get("review_packet"), model)
            if mandatory(d):
                await verify(s, model, d, sources)
            if high_risk(d):
                await assess(s, d, data["untrusted"]["objective"])
            enforce(d, s.checks)
            result = Reply(text=d.model_dump_json())
        except Failure as exc:
            result = Reply(error=exc.code)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            result = Reply(error="invalid_context")

        # The ledger retains every individual attempt, including unknown usage.
        def usage(name: str) -> int | None:
            if not s.events or any(row[name] is None for row in s.events):
                return None
            return sum(int(row[name]) for row in s.events)

        return result.model_copy(
            update=dict(
                inputs=usage("inputs"),
                outputs=usage("outputs"),
                invocations=s.events,
                checks=s.checks,
            )
        )
