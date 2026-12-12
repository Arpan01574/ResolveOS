"""Caller identity is supplied separately by trusted application code."""

import hashlib
import re
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from resolveos.core.errors import Failure


class Data(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        from_attributes=True,
        hide_input_in_errors=True,
        revalidate_instances="always",
    )


type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
type Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type Key = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_.-]{0,79}$")]


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# Defense in depth. Ingestion still requires a trusted, reviewed source.
_PRIVATE = re.compile(
    r"(?i)(?:\x00|-----BEGIN [^-\n]*KEY|bearer\s+\S+|(?:password|secret|api[_-]?key|token|authorization|x-crm-key|database_url)[\"']?\s*[:=]|://[^/\s]+:[^/\s]+@|\$argon2|\$2[aby]\$|eyJ[\w-]+\.[\w-]+\.|(?:ghp_|github_pat_|gsk_|sk-|AKIA)[\w-]{12,}|[\w.+-]+@[\w.-]+\.\w+|(?<!-)\b\d{10,16}\b|evaluation_fixtures|reference_patches|failed_patch_examples|(?:^|[/\\\s])\.env\b)"
)


def safe(value: str) -> str:
    if _PRIVATE.search(value):
        raise Failure(422, "sensitive_or_protected")
    return value


class Kind(StrEnum):
    CLAIM = "claim"
    REQUIREMENT = "requirement"
    FACT = "fact"
    OBJECTIVE = "objective"
    QUESTION = "question"
    HYPOTHESIS = "hypothesis"
    CONSTRAINT = "constraint"
    REFLECTION = "reflection"
    SUMMARY = "summary"
    ATTEMPT = "failed_attempt"
    OBSERVATION = "observation"
    DECISION = "decision"
    CANDIDATE = "candidate"


class State(StrEnum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    SUPPORTED = "corroborated"
    DISPUTED = "disputed"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"


class Source(StrEnum):
    MESSAGE = "message"
    EVENT = "event"
    DOCUMENT = "document"
    API = "api"
    DIAGNOSTIC = "diagnostic"
    LOG = "log"
    EXECUTION = "execution"


class Approval(StrEnum):
    APPROVED = "approved"
    DRAFT = "draft"
    DISPUTED = "disputed"
    REVOKED = "revoked"


class Triple(Data):
    subject: Key
    attribute: Key
    value: Key


class Proposal(Data):
    kind: Kind
    body: Text
    triple: Triple | None = None
    evidence_id: UUID | None = None
    expected: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def check(self) -> "Proposal":
        if self.kind in {Kind.OBSERVATION, Kind.DECISION, Kind.CANDIDATE}:
            raise ValueError("requires dedicated operation")
        if self.kind in {Kind.SUMMARY, Kind.ATTEMPT} and not self.evidence_id:
            raise ValueError("source required")
        if self.triple and self.kind not in {Kind.CLAIM, Kind.REQUIREMENT}:
            raise ValueError("structured claims only")
        safe(self.model_dump_json())
        return self


class Capture(Data):
    source: Literal[Source.API, Source.LOG, Source.DIAGNOSTIC]
    reference: Key
    excerpt: Text
    scope: Label


class Page(Data):
    limit: int = Field(20, ge=1, le=50)
    offset: int = Field(0, ge=0, le=1000000)
