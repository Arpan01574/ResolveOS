"""Validate named CollectCRM response shapes before recording any observation."""

from datetime import time
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, StrictBool, StrictInt, TypeAdapter, ValidationError

from resolveos.core.errors import Failure
from resolveos.memory.contracts import Data


class Dashboard(Data):
    currency: Literal["INR"]
    count: StrictInt
    amount_minor: StrictInt


class Group(Data):
    status: Literal["SETTLED", "FAILED", "PENDING", "REFUNDED"]
    count: StrictInt
    amount_minor: StrictInt


class Audit(Data):
    status: Literal["SETTLED", "FAILED", "PENDING", "REFUNDED"]
    transactions: StrictInt
    total_minor: StrictInt


class Policy(Data):
    id: UUID
    code: str
    version: StrictInt
    effective_at: AwareDatetime
    description: str
    authority: str
    approved: StrictBool
    timezone: str
    opens: time
    closes: time


class Preview(Data):
    policy_id: UUID
    version: StrictInt
    timezone: str
    local_time: AwareDatetime
    allowed: StrictBool
    reason: str


class Productivity(Data):
    attempted: StrictInt
    connected: StrictInt
    denied: StrictInt
    seconds: StrictInt
    average_connected_seconds: float
    activity_seconds: dict[str, StrictInt]
    total_activity_seconds: StrictInt
    successful_collections: StrictInt


SCHEMAS: dict[str, TypeAdapter[Any]] = {
    "policies": TypeAdapter(list[Policy]),
    "eligibility": TypeAdapter(Preview),
    "dashboard": TypeAdapter(Dashboard),
    "breakdown": TypeAdapter(list[Group]),
    "audit": TypeAdapter(list[Audit]),
    "productivity": TypeAdapter(Productivity),
    "logs": TypeAdapter(list[dict[str, Any]]),
}


def check(name: str, data: Any, params: dict[str, Any]) -> None:
    try:
        rows = SCHEMAS[name].validate_python(data)
        if name in ("audit", "breakdown") and len({r.status for r in rows}) != len(rows):
            raise ValueError
        if name == "logs" and any(r.get("request_id") != params["request_id"] for r in rows):
            raise ValueError
    except (ValidationError, ValueError, TypeError, KeyError):
        raise Failure(502, "invalid_response") from None
