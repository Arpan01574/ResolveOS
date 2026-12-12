"""Authenticated projections for local clients."""

from typing import Annotated

from fastapi import APIRouter, Query

from resolveos.agent.models import Payload
from resolveos.memory.manager import MemoryManager
from resolveos.memory.retrieval import Results
from resolveos.memory.sources import Query as Search
from resolveos.services.workspace import Filter, directory, index

from .agent import Agent
from .dependencies import Authorized, Database

router = APIRouter(prefix="/api/v1/organizations/{organization_id}", tags=["workspace"])


@router.get("/workspace")
async def workspace(db: Database, access: Authorized) -> Payload:
    return await directory(db, access)


@router.get("/workspace/issues")
async def listing(db: Database, access: Authorized, q: Annotated[Filter, Query()]) -> Payload:
    return await index(db, access, q)


@router.post("/issues/{issue_id}/knowledge")
async def knowledge(agent: Agent, q: Search) -> Results:
    return await MemoryManager(agent.store).search(q)
