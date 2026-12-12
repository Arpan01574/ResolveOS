from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from resolveos.auth import service
from resolveos.auth.permissions import Access
from resolveos.core.errors import Failure
from resolveos.persistence.models import User


async def session(request: Request) -> AsyncIterator[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] = request.app.state.sessions
    async with factory.begin() as db:
        yield db


# Function scope commits before any response bytes are sent.
Database = Annotated[AsyncSession, Depends(session, scope="function")]


async def current(
    request: Request,
    db: Database,
    token: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> User:
    if not token:
        raise Failure(401, "invalid_credentials")
    return await service.authenticate(db, request.app.state.settings, token.credentials)


Principal = Annotated[User, Depends(current)]


async def organization(
    request: Request, organization_id: UUID, db: Database, user: Principal
) -> Access:
    access = await service.authorize(db, user, organization_id)
    request.state.authorized_org = organization_id
    return access


Authorized = Annotated[Access, Depends(organization)]
