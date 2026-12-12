import asyncio
from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

from asyncpg import PostgresError  # type: ignore[import-untyped]  # Connection startup failures
from fastapi import APIRouter, Query, Request
from sqlalchemy import literal_column, select, text, union_all
from sqlalchemy.exc import SQLAlchemyError

from resolveos.agent.models import Payload
from resolveos.api.agent import router as agent
from resolveos.api.dependencies import Authorized, Database, Principal
from resolveos.api.flow import router as flow
from resolveos.api.product import router as product
from resolveos.api.workspace import router as workspace
from resolveos.auth import service
from resolveos.core.errors import Failure
from resolveos.domain.schemas import (
    EventView,
    IssueView,
    Login,
    MessageView,
    Page,
    Profile,
    Reply,
    Report,
    Token,
)
from resolveos.ops.status import metrics
from resolveos.persistence import issues as queries
from resolveos.persistence.models import Base, Event, Issue, Message
from resolveos.services import issues

router = APIRouter()
v1 = APIRouter(prefix="/api/v1")
resources = APIRouter(prefix="/api/v1/organizations/{organization_id}/issues", tags=["issues"])
Pagination = Annotated[Page, Query()]


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "live"}


@lru_cache(maxsize=1)
def probe() -> Any:
    # One statement. Zero-row branches still resolve columns and check SELECT grants.
    checks: list[Any] = [
        select(literal_column("1")).select_from(table.select().limit(0).subquery())
        for table in Base.metadata.sorted_tables
    ]
    return union_all(
        *checks,
        select(literal_column("1")).where(
            text(
                "EXISTS(SELECT FROM pg_extension WHERE extname='vector') AND (SELECT version_num FROM public.alembic_version)='0007'"
            )
        ),
    )


@router.get("/health/ready")
async def ready(db: Database) -> dict[str, str]:
    try:
        async with asyncio.timeout(4):
            if not await db.scalar(probe()):
                raise Failure(503, "not_ready")
    except (SQLAlchemyError, PostgresError, OSError, TimeoutError):
        raise Failure(503, "not_ready") from None
    return {"status": "ready"}


@v1.get("/organizations/{organization_id}/operations", tags=["operations"])
async def operations(request: Request, db: Database, access: Authorized) -> Payload:
    report = await metrics(db, access)
    report["http_process"] = dict(request.app.state.http_metrics.get(access.organization_id, {}))
    return report


@v1.post("/auth/login")
async def login(request: Request, db: Database, data: Login) -> Token:
    request.app.state.logins.admit(request.client.host if request.client else "unknown")
    with request.app.state.hashes.enter():
        return await service.login(db, request.app.state.settings, data)


@v1.get("/auth/me")
async def me(db: Database, user: Principal) -> Profile:
    return await service.profile(db, user)


@resources.post("", status_code=201, response_model=IssueView)
async def create(request: Request, db: Database, access: Authorized, data: Report) -> Issue:
    return await issues.create(db, access, data, request.state.request_id)


@resources.get("", response_model=list[IssueView])
async def listing(db: Database, access: Authorized, page: Pagination) -> list[Issue]:
    return await queries.listing(db, access, page)


@resources.get("/{issue_id}", response_model=IssueView)
async def get_issue(db: Database, access: Authorized, issue_id: UUID) -> Issue:
    return await queries.fetch(db, access, issue_id)


@resources.post("/{issue_id}/messages", status_code=201, response_model=MessageView)
async def reply(
    request: Request, db: Database, access: Authorized, issue_id: UUID, data: Reply
) -> Message:
    return await issues.reply(db, access, issue_id, data.content, request.state.request_id)


@resources.get("/{issue_id}/messages", response_model=list[MessageView])
async def messages(
    db: Database, access: Authorized, issue_id: UUID, page: Pagination
) -> list[Message]:
    return await queries.history(db, access, issue_id, page, Message)


@resources.get("/{issue_id}/events", response_model=list[EventView])
async def events(db: Database, access: Authorized, issue_id: UUID, page: Pagination) -> list[Event]:
    return await queries.history(db, access, issue_id, page, Event)


router.include_router(resources)
router.include_router(agent)
router.include_router(product)
router.include_router(flow)
router.include_router(workspace)
router.include_router(v1)
