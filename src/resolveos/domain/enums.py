from enum import StrEnum


class Role(StrEnum):
    REQUESTER = "REQUESTER"
    STAKEHOLDER = "STAKEHOLDER"
    ENGINEER = "ENGINEER"
    ADMIN = "ADMIN"


class EventType(StrEnum):
    CREATED = "ISSUE_CREATED"
    MESSAGE = "MESSAGE_ADDED"
