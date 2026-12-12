import asyncio
from collections import deque
from time import monotonic
from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from resolveos.auth.passwords import verify
from resolveos.auth.permissions import Access
from resolveos.auth.tokens import issue_token, subject
from resolveos.core.config import Settings
from resolveos.core.errors import Failure
from resolveos.domain.schemas import Affiliation, Login, Profile, Token
from resolveos.persistence.models import Membership, Organization, User


class LoginWindow:
    """Bound Argon2 work before account lookup. One instance per application event loop."""

    def __init__(self) -> None:
        self.attempts: deque[tuple[float, str]] = deque()

    def admit(self, peer: str) -> None:
        now = monotonic()
        while self.attempts and self.attempts[0][0] <= now - 60:
            self.attempts.popleft()
        if len(self.attempts) >= 60 or sum(p == peer for _, p in self.attempts) >= 12:
            raise Failure(429, "login_rate_limited")
        self.attempts.append((now, peer))


async def login(db: AsyncSession, settings: Settings, data: Login) -> Token:
    user = await db.scalar(select(User).where(User.email == data.email))
    valid = await asyncio.to_thread(
        verify, data.password.get_secret_value(), user.password_hash if user else None
    )
    if not valid or not user or not user.is_active:
        raise Failure(401, "invalid_credentials")
    return issue_token(settings, user.id)


async def authenticate(db: AsyncSession, settings: Settings, bearer: str) -> User:
    uid = subject(settings, bearer)
    user = await db.scalar(select(User).where(User.id == uid, User.is_active))
    if not user:
        raise Failure(401, "invalid_credentials")
    return user


def memberships(uid: UUID) -> Select[tuple[Membership]]:
    return (
        select(Membership)
        .join(Organization)
        .where(Membership.user_id == uid, Organization.is_active, Membership.is_active)
    )


async def profile(db: AsyncSession, user: User) -> Profile:
    rows = await db.scalars(memberships(user.id).order_by(Membership.organization_id))
    return Profile(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        memberships=[Affiliation.model_validate(m) for m in rows],
    )


async def authorize(db: AsyncSession, user: User, organization_id: UUID) -> Access:
    m = await db.scalar(memberships(user.id).where(Membership.organization_id == organization_id))
    if not m:
        raise Failure(404, "not_found")
    return Access(user.id, organization_id, m.role)
