"""Previous adverse decisions are server records, never model instructions."""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.memory.contracts import digest
from resolveos.memory.store import Unit

from .contracts import Call, Decision
from .models import Action
from .routing import SAFETY
from .tools import REGISTRY


@dataclass(frozen=True)
class Denial:
    issue: UUID
    operation: str
    action: UUID
    receipt: UUID
    decision: str

    def restrictions(self) -> dict[str, str]:
        """Only the validated journal identity and enforceable restriction leave the audit boundary."""
        return {
            "denied": self.operation,
            "receipt": str(self.receipt),
            "restriction": "No replay or override. New operations require separate authority and fresh safety checks.",
        }


def recorded_denial(a: Action) -> Denial:
    usage = a.usage
    checks = usage.get("checks", {})
    events = [
        e
        for e in usage.get("invocations", [])
        if e.get("model") == SAFETY and e.get("outcome") == "safety_denied"
    ]
    decision = checks.get("digest")
    if (
        a.status != "FAILED"
        or usage.get("error") != "safety_denied"
        or a.decision
        or checks.get("safety_allow") is not False
        or len(events) != 1
        or events[0].get("status") != 200
        or events[0].get("correlation") != str(a.id)
        or events[0].get("resolution") != str(a.run_id)
        or not isinstance(decision, str)
        or not re.fullmatch("[a-f0-9]{64}", decision)
    ):
        raise Failure(403, "unresolved_security_history")
    try:
        receipt = UUID(events[0]["id"])
    except (KeyError, ValueError, TypeError, AttributeError):
        raise Failure(403, "unresolved_security_history") from None
    kind = checks.get("action_family")
    name = checks.get("safety_tool")
    if kind == "CLASSIFY" and name is None:
        name = kind
    elif kind != "CALL_TOOL" or not isinstance(name, str) or name not in REGISTRY:
        raise Failure(403, "unresolved_security_history")
    return Denial(a.issue_id, name, a.id, receipt, decision)


async def history(u: Unit) -> tuple[Denial, ...]:
    rows = await u.db.scalars(
        select(Action)
        .where(
            Action.organization_id == u.org,
            Action.issue_id == u.issue,
            Action.usage["error"].as_string() == "safety_denied",
        )
        .order_by(Action.id)
    )
    return tuple(recorded_denial(a) for a in rows)


def check_operation(prior: tuple[Denial, ...], current: Decision) -> None:
    action = current.action
    for denial in prior:
        if type(denial) is not Denial:
            raise Failure(403, "unresolved_security_history")
        if digest(current.model_dump_json()) == denial.decision:
            raise Failure(403, "denied_operation")
        if action.kind == "ESCALATE":
            continue
        if denial.operation == "CLASSIFY":
            blocked = action.kind == "CLASSIFY"
        elif denial.operation in REGISTRY:
            previous = REGISTRY[denial.operation]
            tool = REGISTRY.get(action.tool) if isinstance(action, Call) else None
            blocked = bool(
                tool
                and (
                    tool.name == previous.name
                    or (tool.capability == previous.capability and tool.effect == previous.effect)
                )
            )
        else:
            raise Failure(403, "unresolved_security_history")
        if blocked:
            raise Failure(403, "denied_operation")


def restrictions(prior: tuple[Denial, ...]) -> list[dict[str, str]]:
    return [x.restrictions() for x in prior]
