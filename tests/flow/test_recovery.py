"""Process-level crash drills on isolated issues. No child receives a model credential."""

import asyncio
import os
import subprocess
import sys
from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select, update

from evaluation_fixtures.agent.fixture import Script, call, finish, runtime
from evaluation_fixtures.flow.fixture import command, enroll, expedite, view, worker
from resolveos.agent.contracts import Answer
from resolveos.agent.models import Action, Run
from resolveos.core.errors import Failure
from resolveos.flow.models import Job, Notice
from resolveos.flow.queue import claim, fence, renew
from resolveos.flow.worker import Guarded
from resolveos.memory.manager import MemoryManager

pytestmark = pytest.mark.integration


async def child(store, url, mode, code):
    if mode == "restart":
        args = ["resolveos.flow", "--org", str(store.organization_id), "--once", "--limit", "1"]
    else:
        args = [
            "evaluation_fixtures.flow.child",
            mode,
            str(store.organization_id),
            str(store.user_id),
            str(store.issue_id),
        ]
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "VIRTUAL_ENV",
            "PYTHONPATH",
            "HOME",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "LANG",
            "RESOLVEOS_ARTIFACTS",
        }
    }
    env.update(DATABASE_URL=url, RESOLVEOS_FLOW_ENABLED='["REMIND"]')
    result = await asyncio.to_thread(
        subprocess.run, [sys.executable, "-m", *args], env=env, capture_output=True, timeout=60
    )
    assert result.returncode == code, result.stderr[-900:]
    if mode == "restart":
        assert b'"processed": 1' in result.stdout


async def expire(ctx, jid):
    async with ctx.db.begin() as db:
        await db.execute(
            update(Job)
            .where(Job.id == jid)
            .values(expires=func.clock_timestamp() - timedelta(seconds=2))
        )


async def test_two_process_recovery_and_post_commit_crash(ctx, stores, database):
    admin = stores()
    await enroll(ctx, admin)
    await command(admin, "block")
    await expedite(admin, "REMIND")
    await child(admin, database, "claim", 41)
    job = (await view(admin, "followups"))["followups"][0]
    assert job["state"] == "RUNNING" and job["generation"] == 1
    await expire(ctx, job["id"])
    await child(admin, database, "restart", 0)
    await expedite(admin, "REMIND")
    await child(admin, database, "committed", 42)
    attempts = (await view(admin, "attempts"))["attempts"]
    assert sorted(a["outcome"] for a in attempts if a["job_id"] == job["id"]) == [
        "ABANDONED",
        "CLAIMED",
        "CLAIMED",
        "SUCCEEDED",
    ]
    assert not await worker(ctx, database, "REMIND").once()
    async with ctx.db() as db:
        delivered = list(
            await db.scalars(
                select(Notice).where(
                    Notice.issue_id == admin.issue_id, Notice.category == "FOLLOW_UP"
                )
            )
        )
        assert len(delivered) == len({n.key for n in delivered}) == 2


async def test_multi_session_clarification(ctx, stores, database):
    await enroll(ctx, stores())
    store = stores("engineer")
    await child(store, database, "ask", 43)
    async with ctx.db() as db:
        run = await db.scalar(select(Run).where(Run.issue_id == store.issue_id))
        thread = run.thread
    agent = runtime(store, database)
    iid = UUID((await agent.inspect(run.id))["pending"]["id"])
    assert await worker(ctx, database).once()
    assert (await view(store))["status"] == "WAITING_FOR_INPUT"
    await expedite(store, "REMIND")
    assert await worker(ctx, database, "REMIND", maximum=1).once()
    assert len((await view(stores(), "followups"))["followups"]) == 1
    for n in range(2):
        if n == 0:
            assert await agent.respond(run.id, iid, Answer(response="February")) == "RECORDED"
        else:
            with pytest.raises(Failure):
                await agent.respond(run.id, iid, Answer(response="February"))
    script = Script(call("flow_status"), finish)
    w = worker(ctx, database, "RESUME", provider=script)
    assert await w.once() and not await w.once()
    result = await agent.inspect(run.id)
    assert result["status"] == "HANDOFF_REQUIRED" and not result["pending"], await view(
        stores(), "jobs"
    )
    assert len(script.requests) == 2 and "February" in script.requests[0].inputs
    assert (await MemoryManager(store).core.read()).records[-1].answer_id
    async with ctx.db() as db:
        assert (await db.get(Run, run.id)).thread == thread
        assert (
            await db.scalar(select(Action.status).where(Action.run_id == run.id, Action.step == 2))
            == "SUCCEEDED"
        )


async def test_crash_inside_reserved_decision(ctx, stores, database):
    await enroll(ctx, stores())
    store = stores("engineer")
    agent = runtime(store, database)
    rid = await agent.start()
    job = await command(stores(), "dispatch", ref=rid)
    await child(store, database, "model", 44)
    await expire(ctx, job["job"])
    script = Script()
    assert await worker(ctx, database, "RESUME", provider=script).once()
    assert (await agent.inspect(rid))["status"] == "ESCALATED", await view(stores(), "jobs")
    assert not script.requests
    async with ctx.db() as db:
        assert (
            await db.scalar(select(Action.status).where(Action.run_id == rid)) == "UNKNOWN_OUTCOME"
        )


async def test_concurrent_skip_locked_renew_and_fence(ctx, stores, database):
    admin = stores()
    await enroll(ctx, admin)
    await command(admin, "block")
    await expedite(admin, "REMIND")
    w = worker(ctx, database, "REMIND", "TRACK")
    async with ctx.db.begin() as db:
        locked = await db.scalar(
            select(Job)
            .where(Job.issue_id == admin.issue_id, Job.kind == "REMIND")
            .with_for_update()
        )
        low = await asyncio.wait_for(claim(ctx.db, ctx.org.id, w.cfg), 3)
        assert low.kind == "TRACK" and low.id != locked.id
    claims = await asyncio.gather(*(claim(ctx.db, ctx.org.id, w.cfg) for _ in range(5)))
    assert len([c for c in claims if c]) == 1
    original = next(c for c in claims if c)
    async with ctx.db() as db:
        previous = (await fence(db, original, lock=False)).expires
    await renew(ctx.db, original, w.cfg)
    async with ctx.db() as db:
        assert (await fence(db, original, lock=False)).expires > previous
    await expire(ctx, original.id)
    replacement = await claim(ctx.db, ctx.org.id, w.cfg)
    assert replacement.generation == original.generation + 1
    with pytest.raises(Failure, match="lost_lease"):
        await renew(ctx.db, original, w.cfg)
    await w.execute(original)
    await w.execute(replacement)
    await command(admin, "cancel_job", ref=low.id)
    await w.execute(low)
    assert not any(j["state"] == "RUNNING" for j in (await view(admin, "jobs"))["jobs"])
    assert sum(j["state"] == "SUCCEEDED" for j in (await view(admin, "jobs"))["jobs"]) == 1


async def test_rollback_retry_dead_letter_and_replay(ctx, stores, database, monkeypatch):
    admin = stores()
    monkeypatch.setenv("RESOLVEOS_FLOW_ATTEMPTS", "2")
    await enroll(ctx, admin)
    w = worker(ctx, database)
    original = w.apply

    async def unavailable(u, c, j, result):
        await original(u, c, j, result)
        raise OSError("controlled transient failure after scheduling")

    monkeypatch.setattr(w, "apply", unavailable)
    assert await w.once() and not await w.once()
    jobs = (await view(admin, "jobs"))["jobs"]
    assert len(jobs) == 1 and jobs[0]["state"] == "RETRY"
    await expedite(admin, "TRACK")
    assert await w.once()
    failed = (await view(admin, "dead"))["dead"]
    assert len(failed) == 1 and failed[0]["state"] == "DEAD_LETTER"
    assert (await view(admin, "blockers"))["blockers"][0]["category"] == "JOB_FAILED"
    with pytest.raises(Failure):
        await command(stores("engineer"), "recover", ref=failed[0]["id"])
    replay = await command(admin, "recover", ref=failed[0]["id"])
    monkeypatch.setattr(w, "apply", original)
    assert await w.once()
    assert any(
        j["id"] == replay["job"] and j["state"] == "SUCCEEDED"
        for j in (await view(admin, "jobs"))["jobs"]
    )


async def test_late_graph_write_rolled_back_after_cancel(ctx, stores, database):
    await enroll(ctx, stores())
    agent = runtime(stores("engineer"), database)
    rid = await agent.start()
    await command(stores(), "dispatch", ref=rid)
    script = Script(call("issue"), finish)
    w = worker(ctx, database, "TRACK", "RESUME", provider=script)
    lease = await claim(ctx.db, ctx.org.id, w.cfg)
    assert lease.kind == "RESUME"
    await command(stores(), "cancel_job", ref=lease.id)
    await w.execute(lease)
    assert not script.requests
    with pytest.raises(Failure, match="lost_lease"):
        async with Guarded(ctx.db, ctx.org.id, lease.actor, lease.issue, lease).transaction(
            "late", write=True
        ):
            pytest.fail("stale worker entered")
    await agent.cancel(rid)
    with pytest.raises(Failure):
        await command(stores(), "dispatch", ref=rid)


async def test_timeout_heartbeat_and_successful_retry(ctx, stores, database, monkeypatch):
    await enroll(ctx, stores())
    w = worker(ctx, database, timeout=1, heartbeat=0.2, lease=2)
    original = w.external

    async def stalled(*_):
        await asyncio.sleep(20)

    monkeypatch.setattr(w, "external", stalled)
    assert await w.once()
    jobs = (await view(stores(), "jobs"))["jobs"]
    assert jobs[0]["state"] == "RETRY" and jobs[0]["heartbeat"] > jobs[0]["created_at"]
    await expedite(stores(), "TRACK")
    monkeypatch.setattr(w, "external", original)
    assert await w.once()
    jobs = (await view(stores(), "jobs"))["jobs"]
    assert any(j["generation"] == 2 and j["state"] == "SUCCEEDED" for j in jobs)
