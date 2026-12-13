import asyncio
import signal
from argparse import Namespace
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from evaluation_fixtures.flow.fixture import enroll, report, worker
from resolveos.flow import __main__ as cli
from resolveos.flow.models import Job, Pulse
from resolveos.ops import backup


def test_archive_tampering_refused(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    identity = uuid4()
    folder = backup.location(identity)
    folder.mkdir(parents=True)
    import json

    (folder / "database.dump").write_bytes(b"changed")
    (folder / "manifest.json").write_text(
        json.dumps(dict(database="resolveos", id=str(identity), bytes=7, sha256="f" * 64))
    )
    with pytest.raises(ValueError, match="integrity"), backup.Cluster("test").restore(identity):
        pytest.fail("bad archive")
    with pytest.raises(ValueError):
        backup.Cluster("../invalid")


@pytest.mark.integration
async def test_graceful_stop_during_work(ctx, database, monkeypatch):
    store = await report(ctx)
    await enroll(ctx, store)
    w = worker(ctx, database, concurrency=1)
    handlers = {}
    monkeypatch.setattr(signal, "signal", lambda k, v: handlers.update({k: v}))
    orig = w.perform

    async def finish(lease, start):
        handlers[signal.SIGTERM]()
        await asyncio.sleep(0.05)
        await orig(lease, start)

    monkeypatch.setattr(w, "perform", finish)
    assert await cli.run(w, Namespace(once=False, serve=True, drain=False, limit=2)) == 1
    async with ctx.db() as db:
        pulse = await db.scalar(select(Pulse).where(Pulse.organization_id == ctx.org.id))
        assert not pulse.running and pulse.active == 0
        assert await db.scalar(
            select(Job.id).where(Job.issue_id == store.issue_id, Job.state == "SUCCEEDED")
        )


@pytest.mark.integration
async def test_lost_database_session(ctx):
    async with ctx.db() as failing, ctx.db.begin() as control:
        pid = await failing.scalar(text("select pg_backend_pid()"))
        assert await control.scalar(text("select pg_terminate_backend(:pid)"), {"pid": pid})
        with pytest.raises(DBAPIError):
            await failing.execute(text("SELECT 1"))
    assert (await ctx.client.get("/health/ready")).is_success


@pytest.mark.integration
async def test_reject_forged_transition(ctx):
    st = await report(ctx)
    await enroll(ctx, st)
    with pytest.raises(DBAPIError, match="missing closure evidence"):
        async with ctx.db.begin() as db:
            await db.execute(
                text("UPDATE flow_cases SET sequence=sequence+1 WHERE issue_id=:issue"),
                {"issue": st.issue_id},
            )
            await db.execute(
                text("""INSERT INTO flow_events
              (id,organization_id,issue_id,actor_id,sequence,cycle,version,kind,before,after,reason,detail)
              SELECT gen_random_uuid(),i.organization_id,i.id,:actor,c.sequence,c.cycle,i.version,'CLOSURE',i.status,'CLOSED','synthetic','{}'
              FROM issues i JOIN flow_cases c ON c.issue_id=i.id WHERE i.id=:issue"""),
                {"actor": st.user_id, "issue": st.issue_id},
            )
    async with ctx.db() as db:
        assert (
            await db.scalar(
                text("SELECT status FROM issues WHERE id=:issue"), {"issue": st.issue_id}
            )
            != "CLOSED"
        )


@pytest.mark.integration
async def test_unexpected_revision_fails_closed(ctx):
    async with ctx.db.begin() as db:
        await db.execute(text("UPDATE alembic_version SET version_num='future'"))
    try:
        assert (await ctx.client.get("/health/live")).status_code == 200
        response = await ctx.client.get("/health/ready")
        assert response.status_code == 503 and response.json()["error"] == "not_ready"
    finally:
        async with ctx.db.begin() as db:
            await db.execute(text("UPDATE alembic_version SET version_num='0007'"))
    assert (await ctx.client.get("/health/ready")).is_success
