"""Synchronous bounded graph segments. Release the authentication transaction first."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import ValidationError
from pydantic_settings import SettingsError

from resolveos.agent import intake
from resolveos.agent.contracts import Answer
from resolveos.agent.gateway import Config
from resolveos.agent.models import Payload
from resolveos.agent.runtime import Runtime
from resolveos.api.dependencies import Authorized, Database
from resolveos.core.errors import Failure
from resolveos.engineering.contracts import Objective
from resolveos.engineering.views import inspect_run
from resolveos.memory.store import Store

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/issues/{issue_id}/agent/runs", tags=["agent"]
)


def settings() -> Config:
    try:
        return Config()
    except (ValidationError, SettingsError):
        # Invalid optional settings must leave scoped history available. Skip all env sources.
        return Config.model_construct(provider="disabled")


async def runtime(
    request: Request,
    access: Authorized,
    db: Database,
    issue_id: UUID,
    config: Annotated[Config, Depends(settings)],
) -> Runtime:
    await db.commit()
    store = Store(request.app.state.sessions, access.organization_id, access.user_id, issue_id)
    return Runtime(store, request.app.state.settings.database_url.get_secret_value(), config)


Agent = Annotated[Runtime, Depends(runtime)]


@router.post("/engineering", status_code=201)
async def engineering(agent: Agent, data: Objective) -> Payload:
    return await agent.resume(await agent.start(engineering=data))


@router.get("/{run_id}/engineering")
async def progress(agent: Agent, run_id: UUID) -> Payload:
    return await inspect_run(agent.store, run_id)


@router.get("/{run_id}/engineering/attempts/{attempt_id}")
async def attempt(agent: Agent, run_id: UUID, attempt_id: UUID) -> Payload:
    return await inspect_run(agent.store, run_id, attempt_id)


@router.post("", status_code=201)
async def start(agent: Agent) -> Payload:
    rid = await agent.start()
    return await agent.resume(rid)


@router.get("/dispatch")
async def dispatch_state(agent: Agent) -> Payload:
    return await intake.view(agent)


@router.post("/dispatch", status_code=202)
async def dispatch(agent: Agent, data: intake.Confirmation) -> Payload:
    return await intake.submit(agent, data)


@router.post("/{run_id}/interrupts/{interrupt_id}/share")
async def share(
    agent: Agent, run_id: UUID, interrupt_id: UUID, data: intake.Confirmation
) -> Payload:
    return await intake.share(agent, run_id, interrupt_id, data)


@router.get("/{run_id}")
async def status(agent: Agent, run_id: UUID) -> Payload:
    return await agent.inspect(run_id)


@router.get("")
async def latest(agent: Agent) -> Payload:
    return await agent.latest()


@router.get("/{run_id}/events")
async def events(
    agent: Agent, run_id: UUID, after: Annotated[int, Query(ge=0)] = 0
) -> list[Payload]:
    return await agent.events(run_id, after)


@router.post("/{run_id}/cancel")
async def cancel(agent: Agent, run_id: UUID) -> Payload:
    await agent.cancel(run_id)
    return {"status": "CANCELLED"}


@router.post("/{run_id}/resume")
async def resume(agent: Agent, run_id: UUID) -> Payload:
    return await agent.resume(run_id)


@router.post("/{run_id}/interrupts/{interrupt_id}/respond")
async def respond(
    agent: Agent, run_id: UUID, interrupt_id: UUID, data: Answer, resume: bool = True
) -> Payload:
    if result_code := await agent.respond(run_id, interrupt_id, data):
        return dict(status=result_code)
    try:
        result = await agent.inspect(run_id)
    except Failure as exc:
        if exc.status != 404:
            raise
        return await inspect_run(agent.store, run_id)
    return await agent.resume(run_id) if resume and result["status"] == "RUNNING" else result
