import asyncio
import logging
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select, update

from evaluation_fixtures.flow.fixture import enroll, report, worker
from evaluation_fixtures.product.fixture import ready, start
from resolveos.auth.tokens import issue_token, subject
from resolveos.core.admission import Gate
from resolveos.core.errors import Failure
from resolveos.flow.models import Job, Notice, Pulse
from resolveos.flow.pulse import observe
from resolveos.memory.manager import MemoryManager
from resolveos.memory.sources import Query
from resolveos.persistence.models import Membership

pytestmark = pytest.mark.integration


def test_lifetime_and_capacity(config):
    token = issue_token(config, uuid4()).access_token
    config.jwt_minutes = 1
    with pytest.raises(Failure):
        subject(config, token)
    gate = Gate(1)
    with gate.enter(), pytest.raises(Failure), gate.enter():
        pytest.fail("unexpected capacity")
    assert gate.available == 1


async def test_body_limits_and_redaction(ctx, monkeypatch):
    monkeypatch.setattr(ctx.config, "request_bytes", 1024)
    monkeypatch.setattr(ctx.config, "read_seconds", 0.1)
    entries = []
    monkeypatch.setattr(
        logging.getLogger("resolveos.requests"), "log", lambda _, line: entries.append(line)
    )

    async def chunks(delay):
        yield b"x" * 1024
        await asyncio.sleep(delay)
        yield b"y"

    for body, status in [
        (b"x" * 1025, 413),
        (chunks(0), 413),
        (chunks(0.3), 408),
        (b"private-canary", 422),
    ]:
        r = await ctx.client.post(
            ctx.path, headers=ctx.auth() | {"X-Request-ID": "private-canary"}, content=body
        )
        assert r.status_code == status
        assert r.json()["request_id"] == r.headers["X-Request-ID"]
        assert "private-canary" not in r.text and r.headers["X-Error-Category"]
        assert (
            r.headers["Cache-Control"] == "no-store"
            and r.headers["X-Content-Type-Options"] == "nosniff"
        )
        assert r.headers["X-Request-ID"] in entries[-1]
    assert all("private-canary" not in row and "Bearer" not in row for row in entries)
    assert (await ctx.client.get("/health/live")).is_success


async def test_admin_health_and_disabled_provider(ctx, database, monkeypatch):
    monkeypatch.setenv("RESOLVEOS_LLM_PROVIDER", "disabled")
    c = await start(ctx, database)
    await ready(c)
    await enroll(ctx, c.store("admin"))
    normal = await report(ctx)
    root = ctx.path.removesuffix("/issues")
    url = root + "/operations"

    async def status():
        r = await ctx.client.get(url, headers=ctx.auth("admin"))
        assert r.status_code == 200, r.text
        assert "@example" not in r.text and "Bearer " not in r.text
        return r.json()

    assert (await ctx.client.get(url)).status_code == 401
    for role in ("peer", "stake", "owner", "engineer", "outside"):
        assert (await ctx.client.get(url, headers=ctx.auth(role))).status_code in (403, 404)
    w = worker(ctx, database)
    async with observe(w):
        assert (await status())["workers"][0]["health"] == "available"
        assert await w.once()
        async with ctx.db.begin() as db:
            await db.execute(
                update(Pulse)
                .where(Pulse.organization_id == ctx.org.id)
                .values(deadline=func.now() - timedelta(seconds=30))
            )
        assert (await status())["workers"][0]["health"] == "stale"
    s = await status()
    assert s["workers"][0]["health"] == "stopped"
    assert s["counts"]["product_revisions"] == 1 and s["counts"]["agent_interrupts"]["PENDING"] >= 1
    assert s["counts"]["flow_jobs"]["SUCCEEDED"] >= 1 and s["counts"]["flow_notices"] > 0
    assert s["integrations"]["provider"] == "disabled"
    other = (
        await ctx.client.get(
            url.replace(str(ctx.org.id), str(ctx.other.id)), headers=ctx.auth("outside")
        )
    ).json()
    assert (
        not other["workers"]
        and not other["counts"]["flow_jobs"]
        and not other["counts"]["product_revisions"]
    )
    monkeypatch.setenv("RESOLVEOS_LLM_PROVIDER", "invalid")
    for path in ("/health/ready", root + "/notifications", c.path + "/product", c.path + "/flow"):
        assert (await ctx.client.get(path, headers=ctx.auth("admin"))).is_success
    denied = await ctx.client.post(
        f"{ctx.path}/{normal.issue_id}/agent/runs", headers=ctx.auth("engineer")
    )
    assert denied.status_code == 503


async def test_tenant_matrix(ctx, database):
    c = await start(ctx, database)
    await ready(c)
    s = c.store("admin")
    await enroll(ctx, s)
    await worker(ctx, database).once()
    async with ctx.db() as db:
        notice = await db.scalar(select(Notice.id).where(Notice.issue_id == c.issue))
        assert notice
    root = ctx.path.removesuffix("/issues")
    # A token valid in another organization cannot traverse foreign identifiers under either prefix.
    paths = [
        "",
        "/messages",
        "/events",
        "/product",
        "/product?view=tickets",
        "/flow?view=jobs",
        "/flow?view=validation",
        f"/agent/runs/{c.run}",
        f"/agent/runs/{c.run}/engineering",
    ]
    for prefix in (root, root.replace(str(ctx.org.id), str(ctx.other.id))):
        for suffix in paths:
            r = await ctx.client.get(
                f"{prefix}/issues/{c.issue}" + suffix, headers=ctx.auth("outside")
            )
            assert r.status_code in (403, 404), r.text
        assert (
            await ctx.client.post(
                f"{prefix}/notifications/{notice}/read", headers=ctx.auth("outside")
            )
        ).status_code in (403, 404)
    from dataclasses import replace

    foreign = replace(s, organization_id=ctx.other.id, user_id=ctx.users["outside"].id)
    with pytest.raises(Failure):
        await MemoryManager(foreign).search(Query(query="pilot", mode="lexical"))
    with pytest.raises(Failure):
        await MemoryManager(foreign).page((c.issue,))


async def test_write_revalidates_membership_and_backlog(ctx, monkeypatch):
    s = await report(ctx)
    async with s.transaction("read") as u:
        assert u.org == ctx.org.id
    with pytest.raises(Failure, match="authority_changed"):
        async with s.transaction("review", write=True):
            async with ctx.db.begin() as db:
                await db.execute(
                    update(Membership)
                    .where(
                        Membership.organization_id == s.organization_id,
                        Membership.user_id == s.user_id,
                    )
                    .values(is_active=False)
                )
    async with ctx.db.begin() as db:
        await db.execute(
            update(Membership)
            .where(Membership.organization_id == s.organization_id, Membership.user_id == s.user_id)
            .values(is_active=True)
        )
    monkeypatch.setenv("RESOLVEOS_FLOW_BACKLOG", "1")
    for i in range(3):
        next_issue = await report(ctx)
        if i == 2:
            with pytest.raises(Failure, match="queue_capacity"):
                await enroll(ctx, next_issue)
        else:
            await enroll(ctx, next_issue)
    async with ctx.db() as db:
        assert (
            await db.scalar(
                select(func.count()).select_from(Job).where(Job.organization_id == ctx.org.id)
            )
            == 2
        )


def test_embedding_inventory_matches_flat_pinned_cache(tmp_path, monkeypatch):
    from resolveos.ops import status

    monkeypatch.setattr(status, "ROOT", tmp_path)
    monkeypatch.setattr(status, "FILES", {"onnx/model.onnx": ("unused", 4)})
    assert status.integrations(uuid4())["embeddings"] == "missing"
    (tmp_path / "model.onnx").write_bytes(b"test")
    assert status.integrations(uuid4())["embeddings"] == "present_unverified"


def test_login_windows_and_aggregate_recovery(monkeypatch):
    from resolveos.auth import service

    monkeypatch.setattr(service, "monotonic", lambda: 100.0)
    logins = service.LoginWindow()
    for i in range(5):
        for _ in range(12):
            logins.admit(str(i))
        with pytest.raises(Failure, match="login_rate_limited"):
            logins.admit(str(i))
    with pytest.raises(Failure, match="login_rate_limited"):
        logins.admit("fresh")
    assert len(logins.attempts) == 60
    monkeypatch.setattr(service, "monotonic", lambda: 160.0)
    logins.admit("fresh")
    assert len(logins.attempts) == 1


async def test_concurrent_tenant_run_admission(ctx, database, monkeypatch):
    from evaluation_fixtures.agent.fixture import runtime

    monkeypatch.setenv("RESOLVEOS_FLOW_ACTIVE_RUNS", "1")
    one, two = await report(ctx), await report(ctx)
    runs = await asyncio.gather(
        runtime(one, database).start(), runtime(two, database).start(), return_exceptions=True
    )
    assert [e.code for e in runs if isinstance(e, Failure)] == ["run_capacity"]
    from uuid import UUID

    assert sum(isinstance(item, UUID) for item in runs) == 1


async def test_controlled_failure_and_correlation(ctx, monkeypatch):
    import json

    trace = []
    monkeypatch.setattr(
        logging.getLogger("resolveos.memory"),
        "info",
        lambda message: trace.append(json.loads(message)),
    )
    s = await report(ctx)
    url = f"{ctx.path}/{s.issue_id}/flow"
    response = await ctx.client.post(
        url,
        headers=ctx.auth("admin"),
        json=dict(action="enroll", owner=str(ctx.users["engineer"].id), reason="private-canary"),
    )
    assert response.status_code == 200
    assert any(
        row["request_id"] == response.headers["X-Request-ID"]
        and row["issue"] == str(s.issue_id)
        and row["transition"] == "ENROLLED"
        for row in trace
    )
    assert "private-canary" not in str(trace)
    path = ctx.path.removesuffix("/issues") + "/operations"
    assert (await ctx.client.get(path, headers=ctx.auth("admin"))).json()["http_process"][
        "requests"
    ] >= 2
    assert not (
        await ctx.client.get(
            path.replace(str(ctx.org.id), str(ctx.other.id)), headers=ctx.auth("outside")
        )
    ).json()["http_process"]
