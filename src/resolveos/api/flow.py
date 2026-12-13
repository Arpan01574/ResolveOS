"""Scoped ResolveFlow commands and authenticated inbox."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from resolveos.agent.models import Payload
from resolveos.domain.schemas import Page
from resolveos.flow.contracts import Command, Inspect
from resolveos.flow.service import execute
from resolveos.flow.views import inspect, mark, notifications

from .agent import Agent
from .dependencies import Authorized, Database

router = APIRouter(prefix="/api/v1/organizations/{organization_id}", tags=["ownership"])


@router.get("/issues/{issue_id}/flow")
async def view(agent: Agent, q: Annotated[Inspect, Query()]) -> Payload:
    return await inspect(agent.store, q)


@router.post("/issues/{issue_id}/flow")
async def command(agent: Agent, data: Command) -> Payload:
    return await execute(agent.store, data)


@router.get("/notifications")
async def list_inbox(db: Database, access: Authorized, page: Annotated[Page, Query()]) -> Payload:
    return await notifications(db, access, page.limit, page.offset)


@router.post("/notifications/{notice_id}/read")
async def read(db: Database, access: Authorized, notice_id: UUID) -> Payload:
    return await mark(db, access, notice_id)
