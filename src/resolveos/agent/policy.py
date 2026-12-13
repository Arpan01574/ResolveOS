"""Shared decision boundaries. Authorization is still checked at execution."""

from typing import Any


def destination(label: str) -> str | None:
    return {"BUG": "engineering", "NEW_FEATURE": "product", "ENHANCEMENT": "product"}.get(label)


READ_PHASES = {
    "answered_clarification",
    "rechecked_lookup",
    "diagnostics",
    "policy_observation",
    "requester_observation",
}


def restrict(schema: dict[str, Any], kinds: set[str]) -> None:
    action = schema["properties"]["action"]
    keep = []
    for branch in action["anyOf"]:
        field = branch["properties"]["kind"]
        field["enum"] = [kind for kind in field["enum"] if kind in kinds]
        if field["enum"]:
            keep.append(branch)
    action["anyOf"] = keep


CLAIM_GUIDE = """
For CLASSIFY, summary states ONE proposed claim and its basis. label is the proposed classification.
An observation is a tool result. evidence lists only successful action IDs directly supporting this claim.
contradicts lists only IDs that make THIS claim less likely. Never put an ID in both lists for one claim.
Two different readings can jointly support a discrepancy. Other facts are context. Retain real dissent,
use NEEDS_REVIEW for unresolved conflict and name gaps in missing. Do not present a hypothesis as a
verified conclusion. Explain the justified next action in summary. Commitment is decided by the server."""

ROLE_FEEDBACK = (
    "Your previous claim used the same source on both sides. Reassess each cited observation "
    "relative to one precise claim. Preserve actual counterevidence. Submit one coherent "
    "classification with its own evidence, or escalate unresolved conflict."
)


CORRECTIONS = {
    "conflicting_evidence_roles": ("consistency", ROLE_FEEDBACK),
    "invalid_evidence": (
        "evidence",
        "A citation was not a visible completed tool observation. Use only relevant recent action "
        "IDs with data. Retrieve missing evidence with an authorized read or escalate. A discovery "
        "read may have no citations.",
    ),
    "missing_policy_observation": (
        "evidence",
        "The rule alone cannot show what happened. Obtain observed behavior for the same scope "
        "and local time. If a needed input is unavailable, ask for that fact or escalate.",
    ),
}


def category(code: str) -> str:
    if code in {"invalid_review_shape", "missing_review_key", "unexpected_review_key"}:
        return "review_contract"
    if code == "conflicting_evidence_roles":
        return "claim_consistency"
    if code in {"verification_disagreement", "safety_denied", "suspicious_content"}:
        return "semantic_rejection"
    if code in {"invalid_evidence", "invented_citation", "incomplete_support"}:
        return "unsupported_evidence"
    if code in {
        "missing_verification_evidence",
        "ambiguous_classification",
        "missing_policy_observation",
    }:
        return "missing_information"
    if code in {"invalid_decision", "invalid_action"}:
        return "action_contract"
    if code in {
        "permission_denied",
        "provider_auth",
        "independent_verifier_unavailable",
        "forbidden",
    }:
        return "authorization"
    if code in {
        "rate_limit",
        "provider_limit",
        "minute_exhausted",
        "daily_exhausted",
        "campaign_allocation",
        "campaign_exhausted",
        "quota_wait_exhausted",
        "request_too_large",
        "circuit_open",
    }:
        return "capacity"
    return "transport_or_response"
