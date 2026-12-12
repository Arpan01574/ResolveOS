from dataclasses import dataclass
from enum import Enum, auto
from uuid import UUID

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role


class Permission(Enum):
    ISSUE_CREATE = auto()
    ISSUE_READ_OWN = auto()
    ISSUE_READ_ALL = auto()
    ISSUE_MESSAGE_WRITE = auto()
    ISSUE_AUDIT_READ = auto()
    ORGANIZATION_USER_MANAGE = auto()


_BASIC = frozenset(
    {Permission.ISSUE_CREATE, Permission.ISSUE_READ_OWN, Permission.ISSUE_MESSAGE_WRITE}
)
_TEAM = _BASIC | {Permission.ISSUE_READ_ALL}
_GRANTS = {
    Role.REQUESTER: _BASIC,
    Role.STAKEHOLDER: _TEAM,
    Role.ENGINEER: _TEAM | {Permission.ISSUE_AUDIT_READ},
    Role.ADMIN: frozenset(Permission),
}


@dataclass(frozen=True)
class Access:
    user_id: UUID
    organization_id: UUID
    role: Role

    def allows(self, permission: Permission) -> bool:
        return permission in _GRANTS[self.role]

    def require(self, permission: Permission) -> None:
        if not self.allows(permission):
            raise Failure(403, "forbidden")
