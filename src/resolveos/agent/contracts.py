"""The model proposes exactly one operation. Actor and scope are always server supplied."""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from resolveos.core.errors import Failure
from resolveos.memory.contracts import Data, safe

type Classification = Literal[
    "UNKNOWN", "BUG", "ENHANCEMENT", "NEW_FEATURE", "CONFIGURATION_OR_OPERATIONAL", "DUPLICATE"
]
type ActionStatus = Literal[
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    "REJECTED",
    "TIMED_OUT",
    "INFRASTRUCTURE_ERROR",
    "CANCELLED",
    "UNKNOWN_OUTCOME",
]
type Status = Literal[
    "CREATED",
    "RUNNING",
    "WAITING_FOR_INPUT",
    "WAITING_FOR_REVIEW",
    "COMPLETED",
    "HANDOFF_REQUIRED",
    "ESCALATED",
    "BUDGET_EXHAUSTED",
    "FAILED",
    "CANCELLED",
]
ACTIVE = ("CREATED", "RUNNING", "WAITING_FOR_INPUT", "WAITING_FOR_REVIEW")
type Short = Annotated[str, Field(min_length=1, max_length=400)]
type RefList = Annotated[list[UUID], Field(max_length=8)]


class Call(Data):
    kind: Literal["CALL_TOOL"]
    tool: Annotated[str, Field(pattern="^[a-z_]{1,40}$")]
    arguments: Annotated[str, Field(max_length=8000)]
    expected: Short

    @model_validator(mode="after")
    def bound_arguments(self) -> "Call":
        if len(self.arguments) > 2000 and self.tool not in {"product_edit", "ticket_plan"}:
            raise ValueError("arguments too long")
        return self


class Plan(Data):
    kind: Literal["UPDATE_PLAN"]
    steps: list[Short] = Field(min_length=1, max_length=6)
    uncertainty: Short


class Ask(Data):
    kind: Literal["ASK_USER"]
    question: Short
    key: str = Field(pattern="^[a-z][a-z0-9_]{0,63}$")
    ambiguity: Literal[
        "objective",
        "scope",
        "expected",
        "actual",
        "timeframe",
        "reproduction",
        "population",
        "impact",
        "policy",
        "success",
        "solution",
        "conflict",
    ]
    why_needed: Short
    human_only: bool


class Review(Data):
    kind: Literal["REQUEST_REVIEW"]
    category: Literal["CONFLICT", "ACTION", "OPERATOR"]
    proposal: Short


class Classify(Data):
    kind: Literal["CLASSIFY"]
    label: Classification
    certainty: Literal["PROVISIONAL", "EVIDENCE_SUPPORTED", "NEEDS_REVIEW"]
    disposition: Literal[
        "INVESTIGATE", "INTENTIONAL_POLICY_RESTRICTION", "POLICY_MISMATCH", "POTENTIAL_DUPLICATE"
    ]
    contradicts: RefList
    alternative: Classification
    missing: str = Field(max_length=300)


class ConflictProposal(Data):
    kind: Literal["CONFLICT"]
    first: UUID
    second: UUID
    relation: Literal[
        "contradiction", "different_scope", "different_time", "changed", "complementary", "unclear"
    ]
    scope: Short


class Reflection(Data):
    kind: Literal["REFLECT"]
    failed_action: UUID
    lesson: Short
    alternative: Short


class Finish(Data):
    kind: Literal["HANDOFF", "ESCALATE", "RESPOND"]
    destination: Literal["engineering", "product", "operator", "requester"]
    next_step: Short


class Decision(Data):
    summary: Short
    evidence: RefList
    action: Call | Plan | Ask | Review | Classify | ConflictProposal | Reflection | Finish

    @model_validator(mode="after")
    def clean(self) -> "Decision":
        safe(self.model_dump_json())
        if not self.summary.strip():
            raise ValueError("summary")
        return self


def check_claim(d: Decision) -> None:
    """Roles apply only to this proposal's summary and classification, never across claims."""
    x = d.action
    if not isinstance(x, Classify):
        return
    if set(d.evidence).intersection(x.contradicts):
        raise Failure(422, "conflicting_evidence_roles")
    if len(set(d.evidence)) != len(d.evidence) or len(set(x.contradicts)) != len(x.contradicts):
        raise Failure(422, "invalid_evidence")
    if x.certainty == "EVIDENCE_SUPPORTED":
        if x.contradicts or x.label == "UNKNOWN":
            raise Failure(422, "needs_review")
        if not d.evidence:
            raise Failure(422, "insufficient_evidence")


class Answer(Data):
    response: Short
    choice: Literal[
        "ANSWER",
        "PARTIAL",
        "APPROVE",
        "DENY",
        "CHANGES",
        "TESTS",
        "REINVESTIGATE",
        "REJECT",
        "REQUEST_CHANGES",
        "REQUEST_INFORMATION",
    ] = "ANSWER"
    binding: str | None = Field(None, pattern="^[0-9a-f]{64}$")


class Limits(Data):
    calls: int = Field(12, ge=1, le=24)
    tools: int = Field(10, ge=1, le=20)
    retries: int = Field(2, ge=0, le=3)
    reflections: int = Field(3, ge=0, le=5)
    seconds: int = Field(120, ge=1, le=600)
    input_tokens: int = Field(480000, ge=1, le=2000000)
    output_tokens: int = Field(16000, ge=1, le=100000)
    usd: Decimal | None = Field(None, ge=0, le=100)


class Spend(Data):
    repository_reads: int = 0
    source_bytes: int = 0
    attempts: int = 0
    executions: int = 0
    sandbox_ms: int = 0
    calls: int = 0
    tools: int = 0
    retries: int = 0
    reflections: int = 0
    stalled: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    reserved_usd: Decimal | None = None

    def reserve(
        self, limits: Limits, estimate: int, output: int, cost: Decimal | None
    ) -> "Spend | None":
        total = (self.reserved_usd or Decimal(0)) + cost if cost is not None else None
        if (
            self.calls >= limits.calls
            or self.input_tokens + estimate > limits.input_tokens
            or self.output_tokens + output > limits.output_tokens
            or (limits.usd is not None and (total is None or total > limits.usd))
        ):
            return None
        return self.model_copy(
            update=dict(
                calls=self.calls + 1,
                input_tokens=self.input_tokens + estimate,
                output_tokens=self.output_tokens + output,
                reserved_usd=total,
            )
        )
