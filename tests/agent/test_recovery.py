import asyncio
import os
import subprocess
import sys
from uuid import UUID

import pytest
from sqlalchemy import update

from evaluation_fixtures.agent.fixture import Script, ask, call, decision, escalate, finish, runtime
from resolveos.agent.contracts import Answer
from resolveos.core.errors import Failure
from resolveos.memory.contracts import Proposal
from resolveos.memory.manager import MemoryManager
from resolveos.persistence.models import Membership

pytestmark = pytest.mark.integration


def test_new_process(database):
    def invoke(*args):
        return subprocess.check_output(
            [sys.executable, "-m", "tests.agent.restart", *args],
            text=True,
            env={**os.environ, "DATABASE_URL": database},
            timeout=60,
        ).strip()

    assert invoke(*invoke().split()) == "HANDOFF_REQUIRED"


async def test_cancel_during_model(stores, database):
    started, release = asyncio.Event(), asyncio.Event()

    class Pause(Script):
        async def generate(self, req):
            started.set()
            await release.wait()
            return await super().generate(req)

    rt = runtime(stores(), database, provider=Pause(call("note", body="late")))
    rid = await rt.start()
    task = asyncio.create_task(rt.resume(rid))
    await asyncio.wait_for(started.wait(), 20)
    try:
        with pytest.raises(Failure, match="worker_busy"):
            await rt.resume(rid)
        await rt.cancel(rid)
    finally:
        release.set()
    assert (await task)["status"] == "CANCELLED"
    assert len((await MemoryManager(stores()).core.read()).records) == 1


async def test_stale_context(stores, database):
    class Stale(Script):
        async def generate(self, req):
            if not self.requests:
                await MemoryManager(stores()).core.propose(
                    Proposal(kind="claim", body="new evidence")
                )
            return await super().generate(req)

    rt = runtime(stores(), database, provider=Stale(call("note", body="stale"), escalate()))
    rid = await rt.start()
    await rt.resume(rid)
    assert any(e["detail"].get("reason") == "stale_context" for e in await rt.events(rid))
    assert len((await MemoryManager(stores()).core.read()).records) == 2


async def test_interrupted_model(stores, database):
    class Stop(Script):
        async def generate(self, req):
            raise RuntimeError("interrupted process")

    rt = runtime(stores(), database, provider=Stop())
    rid = await rt.start()
    with pytest.raises(RuntimeError):
        await rt.resume(rid)
    fresh = runtime(stores(), database)
    result = await fresh.resume(rid)
    assert result["conclusion"]["reason"] == "interrupted_model_call"
    assert result["spend"]["calls"] == 1 and not fresh.provider.requests


async def test_review(stores, database):
    rt = runtime(
        stores(),
        database,
        decision("REQUEST_REVIEW", category="ACTION", proposal="Review the plan"),
        escalate(),
    )
    rid = await rt.start()
    p = (await rt.resume(rid))["pending"]
    with pytest.raises(Failure):
        await rt.respond(
            rid, UUID(p["id"]), Answer(response="ok", choice="APPROVE", binding="0" * 64)
        )
    await rt.respond(
        rid, UUID(p["id"]), Answer(response="reviewed", choice="APPROVE", binding=p["binding"])
    )
    assert (await rt.resume(rid))["status"] == "ESCALATED"


async def test_partial(stores, database):
    rt = runtime(
        stores(),
        database,
        ask(),
        ask("timezone", "What is the time zone?"),
        call("questions"),
        finish,
    )
    rid = await rt.start()
    p = (await rt.resume(rid))["pending"]
    iid = UUID(p["id"])
    answers = await asyncio.gather(
        *(rt.respond(rid, iid, Answer(response="Friday", choice="PARTIAL")) for _ in range(2)),
        return_exceptions=True,
    )
    assert sum(isinstance(e, Failure) for e in answers) == 1
    state = await rt.resume(rid)
    assert state["pending"]["key"] == "timezone"


async def test_revocation(stores, database, ctx):
    rt = runtime(stores(), database, ask())
    rid = await rt.start()
    await rt.resume(rid)
    async with ctx.db.begin() as db:
        await db.execute(
            update(Membership).where(Membership.user_id == rt.store.user_id).values(is_active=False)
        )
    with pytest.raises(Failure):
        await rt.resume(rid)
