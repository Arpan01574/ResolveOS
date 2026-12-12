from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, SecretStr

from resolveos.domain.enums import EventType, Role


def text(value: str) -> str:
    if not value.strip() or "\0" in value:
        raise ValueError("Expected nonblank text")
    value.encode()
    return value


Name = Annotated[str, Field(max_length=160), AfterValidator(text)]
Body = Annotated[str, Field(max_length=10000), AfterValidator(text)]
Email = Annotated[EmailStr, AfterValidator(str.lower)]
Password = Annotated[SecretStr, Field(min_length=12, max_length=256)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class OrganizationInput(Input):
    name: Name
    slug: str = Field(max_length=63, pattern="^[a-z0-9]+(-[a-z0-9]+)*$")


class Login(Input):
    email: Email
    password: Password


class NewUser(Login):
    full_name: Name


class Assignment(Input):
    email: Email
    organization_id: UUID
    role: Role


class Report(Input):
    title: Annotated[str, Field(max_length=200), AfterValidator(text)] | None = None
    problem_statement: Body


class Reply(Input):
    content: Body


class Page(Input):
    limit: int = Field(25, ge=1, le=100)
    offset: int = Field(0, ge=0, le=100000)


class Token(BaseModel):
    access_token: str
    expires_in: int
    token_type: str = "bearer"


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Affiliation(Output):
    organization_id: UUID
    role: Role


class Profile(Output):
    id: UUID
    email: str
    full_name: str
    memberships: list[Affiliation]


class IssueView(Output):
    id: UUID
    organization_id: UUID
    reported_by: UUID
    title: str | None
    status: str
    classification: str
    version: int
    created_at: datetime
    updated_at: datetime


class EntryView(Output):
    id: UUID
    organization_id: UUID
    issue_id: UUID
    actor_user_id: UUID
    sequence_number: int
    created_at: datetime


class MessageView(EntryView):
    content: str
    message_type: str


class EventView(EntryView):
    event_type: EventType
    request_id: UUID
