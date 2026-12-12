import asyncio
from uuid import UUID

import pytest
from sqlalchemy import text

from evaluation_fixtures.agent.fixture import ask, call, escalate, finish, runtime
from resolveos.agent.contracts import Answer, Limits
from resolveos.core.errors import Failure
from resolveos.memory.manager import MemoryManager

pytestmark = pytest.mark.integration


async def test_resume(stores, database):
    rt = runtime(stores(), database, ask())
    rid = await rt.start()
    result = await rt.resume(rid)
    assert result["status"] == "WAITING_FOR_INPUT", await rt.events(rid)
    iid = UUID(result["pending"]["id"])
    async with rt.store.sessions() as db:
        assert await db.scalar(
            text(
                "SELECT count(*) FROM resolve_graph.checkpoints c JOIN agent_runs r ON c.thread_id=r.thread::text WHERE r.id=:id"
            ),
            {"id": rid},
        )
    other = runtime(stores(), database, call("issue"), finish)
    await other.respond(rid, iid, Answer(response="February"))
    with pytest.raises(Failure):
        await other.respond(rid, iid, Answer(response="February"))
    result = await other.resume(rid)
    assert result["status"] == "HANDOFF_REQUIRED" and result["spend"]["calls"] == 3
    assert (await MemoryManager(stores()).core.read()).records[-1].answer_id
    with pytest.raises(Failure):
        await other.resume(rid)


async def test_unique_and_cancel(stores, database):
    rt = runtime(stores(), database, ask())
    tasks = await asyncio.gather(rt.start(), rt.start(), return_exceptions=True)
    rid = next(v for v in tasks if isinstance(v, UUID))
    assert [e.code for e in tasks if isinstance(e, Failure)] == ["active_run"]
    await rt.resume(rid)
    await rt.cancel(rid)
    assert (await rt.inspect(rid))["status"] == "CANCELLED"
    with pytest.raises(Failure):
        await rt.resume(rid)


async def test_budget(stores, database):
    rt = runtime(stores(), database, call("issue"), escalate())
    rid = await rt.start(limits=Limits(calls=1))
    status = await rt.resume(rid)
    assert status["status"] == "BUDGET_EXHAUSTED"
    assert status["spend"]["calls"] == 1 and len(rt.provider.requests) == 1


async def test_replay(stores, database):
    rt = runtime(stores(), database, call("note", body="candidate"), call("issue"), finish)
    rid = await rt.start()
    await rt.decide(rid, 1)
    await rt.execute(rid, 1)
    await rt.execute(rid, 1)
    result = await rt.resume(rid)
    assert result["status"] == "HANDOFF_REQUIRED"
    assert result["spend"]["calls"] == 3
    assert len((await MemoryManager(stores()).core.read()).records) == 2
