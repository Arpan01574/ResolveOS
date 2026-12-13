"""Only typed business operations cross the API boundary. Job payloads are database references."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from resolveos.memory.contracts import Data, Key, Label, Text, safe
from resolveos.product.contracts import Hash

type JobKind = Literal["TRACK", "POLL", "REMIND", "RESUME"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RESOLVEOS_FLOW_", extra="ignore", env_ignore_empty=True
    )
    auto_org: UUID | None = None
    worker: Key = "local"
    enabled: set[JobKind] = {"TRACK", "REMIND", "RESUME", "POLL"}
    poll: float = Field(3, ge=0.1, le=300)
    backlog: int = Field(1000, ge=1, le=100000)
    active_runs: int = Field(64, ge=1, le=1000)
    concurrency: int = Field(2, ge=1, le=8)
    lease: int = Field(90, ge=2, le=1800)
    heartbeat: float = Field(20, ge=0.2, le=600)
    attempts: int = Field(3, ge=1, le=10)
    backoff: int = Field(15, ge=1, le=900)
    ceiling: int = Field(900, ge=1, le=86400)
    timeout: int = Field(180, ge=1, le=900)
    grace: int = Field(30, ge=1, le=300)
    tracking: int = Field(3600, ge=1, le=604800)
    reminder: int = Field(86400, ge=1, le=2592000)
    validation_reminder: int = Field(172800, ge=1, le=2592000)
    maximum: int = Field(3, ge=0, le=10)
    remote: bool = False
    resume: bool = False
    investigation_issue: UUID | None = None
    continuation_run: UUID | None = None
    unsent_action: UUID | None = None
    recovery_run: UUID | None = None
    recheck_run: UUID | None = None
    daily_retry_run: UUID | None = None
    transport_retry_run: UUID | None = None
    repair_profile: Literal["collection_dashboard", "date_boundary"] | None = None
    campaign: Key | None = None

    @model_validator(mode="after")
    def check(self) -> "Settings":
        if (
            self.heartbeat >= self.lease
            or self.ceiling < self.backoff
            or not self.enabled
            or (self.resume and not self.campaign)
            or (self.unsent_action and (not self.continuation_run or not self.resume))
        ):
            raise ValueError("invalid worker policy")
        return self


class Reason(Data):
    reason: Text

    @model_validator(mode="after")
    def check(self) -> "Reason":
        safe(self.model_dump_json())
        return self


class Enroll(Reason):
    action: Literal["enroll", "transfer"]
    owner: UUID


class Transition(Reason):
    action: Literal["investigate", "propose", "escalate", "cancel", "reopen", "close"]


class TicketAction(Reason):
    action: Literal[
        "assign", "begin", "review", "complete", "progress", "restart", "supersede", "cancel_ticket"
    ]
    ticket: UUID
    expected: int = Field(ge=1)
    owner: UUID | None = None


class Manual(Reason):
    action: Literal["block", "unblock"]
    ticket: UUID | None = None
    blocker: UUID | None = None


class Link(Reason):
    action: Literal["link"]
    kind: Literal["POTENTIAL", "RELATED", "DUPLICATE", "DISTINCT", "RECURRENCE"]
    related: UUID


class Goal(Reason):
    action: Literal["target"]
    kind: Literal["PRODUCT", "REPAIR", "OPERATIONAL", "DUPLICATE"]
    expected: Text
    observed: Text
    population: Label
    verification: UUID | None = None
    scope: Label
    policy: Label | None = None


type Purpose = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_.-]{0,164}$")]


class Attest(Reason):
    action: Literal["attest"]
    target: UUID
    environment: Label
    artifact: Hash
    purpose: Purpose


class Receipt(Reason):
    action: Literal["deliver"]
    target: UUID
    environment: Label
    artifact: Hash
    evidence: UUID


class Check(Data):
    outcome: Literal["PASSED", "FAILED", "NOT_EXECUTED", "BLOCKED", "NEEDS_REVIEW"]
    method: Label
    evidence: UUID


class Measurement(Data):
    observed: float = Field(allow_inf_nan=False, strict=True)
    population: Label
    unit: Label
    start: AwareDatetime
    end: AwareDatetime
    comparison: Text
    limitation: Text
    evidence: UUID
    met: bool


class Verify(Reason):
    action: Literal["validate"]
    binding: Hash
    checks: dict[Purpose, Check] = Field(max_length=192)
    measures: dict[Key, Measurement] = Field(default_factory=dict, max_length=10)


class InspectDelivery(Reason):
    action: Literal["validate_delivery"]
    binding: Hash
    outcome: Literal["PASSED", "FAILED"]


class Feedback(Reason):
    action: Literal["respond"]
    binding: Hash
    request: UUID
    outcome: Literal[
        "RESOLVED", "PARTIALLY_RESOLVED", "NOT_RESOLVED", "UNABLE_TO_VALIDATE", "MORE_INFORMATION"
    ]


class JobControl(Reason):
    action: Literal["cancel_job", "recover", "dispatch", "watch"]
    ref: UUID


class UseHistory(Reason):
    action: Literal["use_history", "withdraw_history"]
    document: UUID
    source: UUID


class Promote(Reason):
    action: Literal["promote"]
    candidate: UUID


Command = Annotated[
    Enroll
    | Transition
    | TicketAction
    | Manual
    | Link
    | Goal
    | Attest
    | Receipt
    | Verify
    | InspectDelivery
    | Feedback
    | JobControl
    | UseHistory
    | Promote,
    Field(discriminator="action"),
]


class Inspect(Data):
    view: Literal[
        "progress",
        "history",
        "tickets",
        "blockers",
        "validation",
        "jobs",
        "attempts",
        "followups",
        "links",
        "remote",
        "lessons",
        "history_sources",
        "dead",
    ] = "progress"
    offset: int = Field(0, ge=0, le=100000)
    limit: int = Field(30, ge=1, le=100)
