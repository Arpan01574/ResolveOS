"""Only editable sections are accepted from the planner. The service binds all identities."""

import json
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from resolveos.memory.contracts import Data, Key, Label, Text, digest

type Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=400)]
type Lines = Annotated[list[Line], Field(max_length=12)]
type Keys = Annotated[list[Key], Field(max_length=32)]
type Sources = Annotated[list[UUID], Field(min_length=1, max_length=8)]
type Priority = Literal["must", "should", "could", "wont"]
type Number = Annotated[int, Field(strict=True, ge=1, le=100)]
type Hash = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


def canonical(data: object) -> str:
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )


def fingerprint(data: object) -> str:
    return digest(canonical(data))


class Finding(Data):
    statement: Line
    sources: Sources


class Stakeholder(Data):
    group: Label
    interest: Line
    message: UUID


class Discovery(Data):
    summary: Line
    problem: Finding
    workflow: Line
    users: list[Label] = Field(min_length=1, max_length=10)
    stakeholders: list[Stakeholder] = Field(min_length=1, max_length=12)
    capabilities: Finding
    objectives: dict[Key, Finding] = Field(min_length=1, max_length=8)
    non_goals: Lines = []


class Alternative(Finding):
    automation: Literal["ai", "non_ai"]
    benefit: Line
    limitation: Line
    effort: Literal["low", "medium", "high", "unknown"]
    tradeoff: Line


class Solution(Data):
    options: dict[Key, Alternative] = Field(min_length=1, max_length=6)
    selected: Key | None = None
    rationale: Line
    confidence: Literal["low", "medium", "high"]
    feasibility: Finding
    dependencies: Lines = []
    constraints: Lines
    security: Line | None = None
    risks: dict[Label, Line] = Field(max_length=10)


class Criterion(Data):
    given: Line
    when: Line
    then: Line
    verification: Line


class Requirement(Finding):
    kind: Literal[
        "functional",
        "security",
        "performance",
        "operational",
        "accessibility",
        "compliance",
        "data",
        "usability",
    ]
    priority: Priority
    rationale: Line
    users: Label
    objective: Key
    depends: Keys = []
    criteria: dict[Key, Criterion] = Field(default_factory=dict, max_length=8)
    edge_cases: Lines = []
    access: Literal["unchanged", "assigned_only", "expanded"] = "unchanged"


class Metric(Data):
    objective: Key
    unit: Label
    population: Label
    window: Label
    method: Line
    baseline: Literal["unknown", "observed", "reported"]
    value: float | None = Field(None, allow_inf_nan=False, strict=True)
    source: UUID | None = None
    field: Key | None = None
    target: float | None = Field(None, allow_inf_nan=False, strict=True)
    basis: Line | None = None
    measurement_plan: Line | None = None

    @model_validator(mode="after")
    def consistent(self) -> "Metric":
        if self.baseline == "unknown":
            if self.value is not None or self.source or self.field or not self.measurement_plan:
                raise ValueError("unmeasured baseline needs a plan")
        elif (
            self.value is None
            or not self.source
            or (self.baseline == "observed") != bool(self.field)
        ):
            raise ValueError("baseline provenance")
        if self.target is not None and not self.basis:
            raise ValueError("unsupported target")
        return self


class Sections(Data):
    discovery: Discovery | None = None
    solution: Solution | None = None
    requirements: dict[Key, Requirement] = Field(default_factory=dict, max_length=24)
    metrics: dict[Key, Metric] = Field(default_factory=dict, max_length=10)
    assumptions: Lines = []
    questions: Lines = []


class Position(Data):
    message: UUID
    requirement: Key
    feature: Key
    population: Key
    operation: Key
    condition: Key
    attribute: Key
    value: Key

    def subject(self) -> str:
        return "product." + fingerprint(
            [self.feature, self.population, self.operation, self.condition]
        )


class Edit(Data):
    expected: int = Field(strict=True, ge=0, lt=100)
    reason: Line
    sections: Sections
    positions: list[Position] = Field(default_factory=list, max_length=6)
    possible_conflicts: list[tuple[UUID, UUID]] = Field(default_factory=list, max_length=6)


class Citation(Data):
    kind: str
    documents: list[UUID] = Field(default_factory=list, max_length=3)
    actor: UUID
    at: str
    digest: Hash
    scope: dict[str, str | int | None] = {}


class Document(Data):
    request: UUID
    original: Text
    issue_version: int
    sections: Sections
    sources: dict[UUID, Citation]
    positions: dict[UUID, Position] = Field(max_length=60)
    conflicts: list[UUID] = Field(max_length=100)
    resolutions: dict[UUID, UUID]
    previous_approval: UUID | None
    reviewer: UUID | None


class Readiness(Data):
    blockers: list[str]
    warnings: list[str]

    @property
    def ready(self) -> bool:
        return not self.blockers


class Assignment(Data):
    reviewer: UUID | None


class Resolve(Data):
    expected: Number
    conflict: UUID
    selected: UUID
    reason: Label
    replacement: Requirement


class Target(Data):
    number: Number
    digest: Hash


class Inspect(Data):
    view: Literal[
        "status",
        "discovery",
        "solution",
        "requirements",
        "metrics",
        "sources",
        "positions",
        "conflicts",
        "compare",
        "tickets",
        "trace",
        "schema",
    ] = "status"
    number: Number | None = None
    key: Key | None = None
    offset: int = Field(0, ge=0, le=64000)


class Work(Data):
    title: Label
    category: Literal[
        "backend",
        "database",
        "frontend",
        "ai",
        "security",
        "testing",
        "operations",
        "documentation",
    ]
    scope: Line
    non_goals: Lines = []
    priority: Priority
    coverage: dict[Key, Keys] = Field(min_length=1, max_length=24)
    depends: Keys = []
    verification: Line


class Proposal(Target):
    tickets: dict[Key, Work] = Field(min_length=1, max_length=32)


class Release(Target):
    plan: Hash
    reconcile: list[UUID] = Field(default_factory=list, max_length=32)
