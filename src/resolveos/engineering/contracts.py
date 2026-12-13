"""No model-controlled repository, command, profile, identity or external target."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from resolveos.memory.contracts import Data, Label
from resolveos.sandbox.workspace import Patch


class Objective(Data):
    profile: Literal[
        "collection_dashboard", "date_boundary", "candidate_verification", "investigate_only"
    ]
    expected: str = Field(min_length=8, max_length=340)
    observed: str = Field(min_length=8, max_length=340)
    scope: Label


class Hypothesis(Data):
    symbol: Label
    line: int = Field(ge=1, le=65536)
    cause: str = Field(min_length=10, max_length=340)
    uncertainty: Label
    contrary: list[UUID] = Field(max_length=4)
    reproduction: Label


class Candidate(Data):
    baseline: str = Field(pattern="^[a-f0-9]{64}$")
    hypothesis: UUID
    rationale: Label
    risk: Label
    patch: Patch


class ReviewReport(Data):
    candidate_digest: str = Field(pattern="^[a-f0-9]{64}$")
    verification: str = Field(min_length=36, max_length=36)
    supporting: dict[str, bool] = Field(min_length=1, max_length=8)
    addresses_problem: bool
    evidence_consistent: bool
    concerns: list[Label] = Field(max_length=4)
    requires_more_tests: bool
    recommendation: Literal["ACCEPT", "REVISE", "INSUFFICIENT"]

    @property
    def acceptable(self) -> bool:
        return (
            self.addresses_problem
            and self.evidence_consistent
            and not self.requires_more_tests
            and self.recommendation == "ACCEPT"
            and not self.concerns
            and all(self.supporting.values())
        )
