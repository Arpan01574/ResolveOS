"""Business progress is distinct from private technical journal entries."""

from typing import Annotated

from fastapi import APIRouter, Query

from resolveos.agent.models import Payload
from resolveos.product.contracts import Assignment, Release, Resolve, Target
from resolveos.product.governance import archive, disclose
from resolveos.product.revisions import appoint, resolve
from resolveos.product.tickets import release
from resolveos.product.views import View, inspect

from .agent import Agent

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/issues/{issue_id}/product", tags=["product"]
)


@router.post("/runs", status_code=201)
async def start(agent: Agent) -> Payload:
    return await agent.resume(await agent.start(product=True))


@router.get("")
async def view(agent: Agent, query: Annotated[View, Query()]) -> Payload:
    return await inspect(agent.store, query)


@router.post("/authority")
async def assign(agent: Agent, data: Assignment) -> Payload:
    return {"generation": await appoint(agent.store, data)}


@router.post("/disclose")
async def share(agent: Agent, data: Target) -> Payload:
    await disclose(agent.store, data)
    return {"number": data.number}


@router.post("/archive")
async def preserve(agent: Agent, data: Target) -> Payload:
    return {"document": await archive(agent.store, data)}


@router.post("/resolve")
async def decide(agent: Agent, data: Resolve) -> Payload:
    return {"number": await resolve(agent.store, data)}


@router.post("/tickets")
async def issue(agent: Agent, data: Release) -> Payload:
    return {"tickets": await release(agent.store, data)}
