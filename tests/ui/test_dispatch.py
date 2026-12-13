"""Real API and worker execution with an explicitly scripted provider, never a real key."""

from uuid import UUID

import pytest
from sqlalchemy import select

from evaluation_fixtures.agent.fixture import Script, ask, call, finish, runtime
from evaluation_fixtures.flow.fixture import enroll, worker
from resolveos.agent.intake import plan
from resolveos.agent.models import Run
from resolveos.core.errors import Failure
from resolveos.flow.contracts import Settings
from resolveos.flow.models import Job, Notice
from resolveos.memory.store import Store

pytestmark = pytest.mark.integration


async def test_private_until_shared_and_durable_answer(ctx, database, issue):
    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store, "admin")
    root = issue + "/agent/runs"
    api = root + "/dispatch"

    async def read(role):
        r = await ctx.client.get(api, headers=ctx.auth(role))
        assert r.is_success, r.text
        return r.json()

    assert (await read("admin")) == {"reason": "provider_disabled"}
    for role in ("admin", "owner", "outside", "engineer"):
        assert (
            await ctx.client.post(api, headers=ctx.auth(role), json={"binding": "a" * 64})
        ).status_code in {403, 404, 503}
    agent = runtime(store, database)
    async with store.transaction("test") as u:
        selected = await plan(u, Settings())
    rid = await agent.create(
        "fixture", agent.config.limits(), dispatch=selected, campaign="controlled"
    )
    with pytest.raises(Failure, match="worker_required"):
        await agent.resume(rid)
    script = Script(call("conversation"), ask())
    assert await worker(ctx, database, "RESUME", provider=script).once()
    status = await agent.inspect(rid)
    assert status["status"] == "WAITING_FOR_INPUT", status["conclusion"]
    p = status["pending"]
    endpoint = f"{root}/{rid}/interrupts/{p['id']}"
    answer = dict(response="Last Friday", binding=p["binding"])
    assert "question" not in await read("owner")
    assert (
        await ctx.client.post(endpoint + "/respond", headers=ctx.auth(), json=answer)
    ).status_code == 404
    for role in ("owner", "engineer", "stake"):
        assert (
            await ctx.client.post(
                endpoint + "/share", headers=ctx.auth(role), json={"binding": p["binding"]}
            )
        ).status_code in (403, 404)
    for _ in range(2):
        result = await ctx.client.post(
            endpoint + "/share", headers=ctx.auth("admin"), json={"binding": p["binding"]}
        )
        assert result.is_success, result.text
    assert "question" not in await read("stake")
    assert (await read("owner"))["question"]["question"] == p["question"]
    assert (await ctx.client.get(root + f"/{rid}", headers=ctx.auth())).status_code == 404
    assert (
        await ctx.client.post(
            endpoint + "/respond", headers=ctx.auth(), json=answer | {"binding": "a" * 64}
        )
    ).status_code == 409
    result = await ctx.client.post(endpoint + "/respond", headers=ctx.auth(), json=answer)
    assert result.is_success, result.text
    assert (
        await ctx.client.post(endpoint + "/respond", headers=ctx.auth(), json=answer)
    ).status_code in (404, 409)
    assert "question" not in await read("owner")
    next_script = Script(call("conversation"), finish)
    resume = worker(ctx, database, "RESUME", provider=next_script)
    assert await resume.once()
    assert not await resume.once()
    assert (await agent.inspect(rid))["status"] == "HANDOFF_REQUIRED"
    async with ctx.db() as db:
        jobs = list(await db.scalars(select(Job).where(Job.run_id == rid)))
        assert len(jobs) == 2 and all(
            j.state == "SUCCEEDED" and j.campaign == "controlled" for j in jobs
        )
        assert (
            len(
                list(
                    await db.scalars(
                        select(Notice).where(
                            Notice.issue_id == store.issue_id, Notice.key == "question/" + p["id"]
                        )
                    )
                )
            )
            == 1
        )
        assert (await db.get(Run, rid)).checkpoint
    assert len(script.requests) == len(next_script.requests) == 2


async def test_dispatch_is_owner_bound_and_stale_intake_rejected(ctx, database, issue):
    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store, "admin")
    async with store.transaction("test") as u:
        selected = await plan(u, Settings())
        assert selected.stage == "investigation"
    peer = Store(ctx.db, ctx.org.id, ctx.users["engineer"].id, store.issue_id)
    async with peer.transaction("test") as u:
        with pytest.raises(Failure, match="owner_required"):
            await plan(u, Settings())
    assert (
        await ctx.client.post(
            issue + "/messages", headers=ctx.auth(), json={"content": "More detail"}
        )
    ).is_success
    a = runtime(store, database)
    with pytest.raises(Failure, match="stale_dispatch"):
        await a.create("fixture", a.config.limits(), dispatch=selected, campaign="controlled")
    async with ctx.db() as db:
        assert not await db.scalar(select(Run).where(Run.issue_id == store.issue_id))


@pytest.mark.parametrize(
    "label,destination,expected",
    [
        ("ENHANCEMENT", "product", "product"),
        ("NEW_FEATURE", "product", "product"),
        ("BUG", "engineering", "engineering"),
        ("CONFIGURATION_OR_OPERATIONAL", "engineering", None),
        ("ENHANCEMENT", "engineering", None),
    ],
)
async def test_specialist_selection_requires_consistent_handoff(
    ctx, database, issue, label, destination, expected
):
    # Seed a controlled completed handoff in a disposable DB. No model or worker runs.
    from resolveos.agent.routing import PROFILE
    from resolveos.agent.service import end, get_run
    from resolveos.persistence.issues import fetch

    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store, "admin")
    a = runtime(store, database)
    cfg = Settings(repair_profile="collection_dashboard")
    async with store.transaction("test") as u:
        first = await plan(u, cfg)
    rid = await a.create(PROFILE, a.config.limits(), dispatch=first, campaign="controlled")
    async with store.transaction("test", write=True) as u:
        row = await get_run(u, rid)
        current = await fetch(u.db, u.access, u.issue)
        current.classification = label
        row.disposition = dict(label=label, committed=True, evidence=["controlled"])
        await end(u, row, "HANDOFF_REQUIRED", "HANDOFF", destination=destination)
    async with store.transaction("test") as u:
        if not expected:
            with pytest.raises(Failure, match="review_outcome"):
                await plan(u, cfg)
            return
        if expected == "engineering":
            with pytest.raises(Failure, match="repository_not_delegated"):
                await plan(u, Settings())
        handoff = await plan(u, cfg)
        assert handoff.prior == rid and handoff.stage == expected
    assert (
        await ctx.client.post(
            issue + "/messages", headers=ctx.auth(), json={"content": "Changed scope"}
        )
    ).is_success
    async with store.transaction("test") as u:
        assert (await plan(u, cfg)).stage == "investigation"


async def test_unapproved_issue_cannot_launch(ctx, issue):
    from resolveos.flow.isolated import launch

    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store, "admin")
    with pytest.raises(Failure, match="approved_target_required"):
        await launch(store, "0" * 64)


async def test_http_owner_queue_no_provider_on_request(ctx, database, issue, tmp_path, monkeypatch):
    # Transport double exercises the HTTP-to-worker boundary without a provider account.
    from evaluation_fixtures.agent.fixture import escalate
    from resolveos.agent.models import Action
    from resolveos.agent.quota import Ledger
    from resolveos.agent.routing import GUARD
    from resolveos.api.agent import settings
    from tests.agent.test_orchestration import config, stub

    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store, "admin")
    cfg = config(tmp_path, ctx.org.id, campaign="controlled")
    monkeypatch.chdir(tmp_path)
    cfg.options = cfg.options.model_copy(
        update={"ledger": tmp_path / ".resolve_cache" / "groq.sqlite3"}
    )
    with Ledger(cfg.options).transaction():
        pass
    app = ctx.client._transport.app
    monkeypatch.setitem(app.dependency_overrides, settings, lambda: cfg)
    monkeypatch.setattr("resolveos.flow.worker.Config", lambda: cfg)
    monkeypatch.setenv("RESOLVEOS_FLOW_RESUME", "true")
    monkeypatch.setenv("RESOLVEOS_FLOW_CAMPAIGN", "controlled")
    monkeypatch.setenv("RESOLVEOS_FLOW_INVESTIGATION_ISSUE", str(store.issue_id))
    recorded = stub(monkeypatch, lambda model, text: "0.001" if model == GUARD else escalate())
    api = issue + "/agent/runs/dispatch"
    owner = ctx.auth("admin")
    preview = (await ctx.client.get(api, headers=owner)).json()
    assert preview["stage"] == "investigation"
    body = {"binding": preview["binding"]}
    for role in ("owner", "engineer", "stake"):
        assert (await ctx.client.post(api, headers=ctx.auth(role), json=body)).status_code == 403
    assert (
        await ctx.client.post(api, headers=owner, json=body | {"stage": "engineering"})
    ).status_code == 422
    response = await ctx.client.post(api, headers=owner, json=body)
    assert response.status_code == 202, response.text
    assert (await ctx.client.post(api, headers=owner, json=body)).status_code == 409
    assert recorded == []
    rid = UUID(response.json()["id"])
    assert (
        await ctx.client.post(issue + f"/agent/runs/{rid}/resume", headers=owner, json={})
    ).status_code == 403
    w = worker(ctx, database, "RESUME")
    assert await w.once() and not await w.once()
    async with ctx.db() as db:
        row = await db.get(Run, rid)
        assert row.status == "ESCALATED", row.conclusion
        action = await db.scalar(select(Action).where(Action.run_id == rid))
        envelopes = action.usage["invocations"]
        assert len(envelopes) == len(recorded) > 0
        assert any(entry["body_bytes"] > entry["schema_bytes"] > 0 for entry in envelopes)
        print(
            "Controlled HTTP envelope bytes",
            [(e["task"], e["body_bytes"], e["schema_bytes"]) for e in envelopes],
        )


async def test_worker_refuses_changed_screening_backend(
    ctx, database, issue, tmp_path, monkeypatch
):
    from resolveos.agent.quota import Ledger
    from resolveos.api.agent import settings
    from tests.agent.test_orchestration import config

    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store, "admin")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RESOLVEOS_FLOW_RESUME", "true")
    monkeypatch.setenv("RESOLVEOS_FLOW_CAMPAIGN", "guard_test")
    monkeypatch.setenv("RESOLVEOS_FLOW_INVESTIGATION_ISSUE", str(store.issue_id))
    cfg = config(tmp_path, ctx.org.id, campaign="guard_test")
    cfg.options = cfg.options.model_copy(
        update={"ledger": tmp_path / ".resolve_cache" / "groq.sqlite3"}
    )
    with Ledger(cfg.options).transaction():
        pass
    monkeypatch.setitem(ctx.client._transport.app.dependency_overrides, settings, lambda: cfg)
    path = issue + "/agent/runs/dispatch"
    owner = ctx.auth("admin")
    preview = (await ctx.client.get(path, headers=owner)).json()
    accepted = await ctx.client.post(path, headers=owner, json={"binding": preview["binding"]})
    assert accepted.status_code == 202
    rid = UUID(accepted.json()["id"])
    changed = cfg.model_copy(deep=True)
    changed.options = cfg.options.model_copy(update={"guard_backend": "local"})
    monkeypatch.setattr("resolveos.flow.worker.Config", lambda: changed)
    assert await worker(ctx, database, "RESUME").once()
    async with ctx.db() as db:
        job = await db.scalar(select(Job).where(Job.run_id == rid))
        assert job.error == "worker_generation_mismatch"
    with Ledger(cfg.options).snapshot() as db:
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0
