"""Real HTTP, checkpoints, PostgreSQL and worker. Only the provider is scripted."""

import json
from uuid import UUID

import pytest
from sqlalchemy import select

from evaluation_fixtures.agent.fixture import ask, call, classify, finish
from evaluation_fixtures.flow.fixture import enroll, worker
from resolveos.agent.models import Action, Run
from resolveos.agent.quota import Ledger
from resolveos.agent.routing import GUARD, MODELS, SAFETY, SECONDARY
from resolveos.api.agent import settings
from resolveos.flow.models import Job
from resolveos.memory.store import Store
from tests.agent.test_orchestration import config, stub
from tests.agent.test_review_bridge import GOOD

pytestmark = pytest.mark.integration


async def setup_dispatch(ctx, issue, tmp_path, monkeypatch):
    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store, "admin")
    cfg = config(
        tmp_path,
        ctx.org.id,
        campaign="controlled",
        campaign_calls=80,
        campaign_tokens=250000,
        calls=14,
        assessments=8,
        quotas={m: (100, 500, 80000, 500000) for m in MODELS},
    )
    monkeypatch.chdir(tmp_path)
    cfg.options = cfg.options.model_copy(
        update={"ledger": tmp_path / ".resolve_cache" / "groq.sqlite3"}
    )
    with Ledger(cfg.options).transaction():
        pass
    monkeypatch.setitem(ctx.client._transport.app.dependency_overrides, settings, lambda: cfg)
    monkeypatch.setattr("resolveos.flow.worker.Config", lambda: cfg)
    for k, v in dict(
        RESUME="true", CAMPAIGN="controlled", INVESTIGATION_ISSUE=str(store.issue_id)
    ).items():
        monkeypatch.setenv("RESOLVEOS_FLOW_" + k, v)
    return cfg


@pytest.mark.parametrize("conflicts", [0, 1, 2])
async def test_correct_destination_before_terminal_commit(
    ctx, database, issue, tmp_path, monkeypatch, conflicts
):
    from pathlib import Path

    from resolveos.sandbox import workspace

    monkeypatch.setattr(workspace, "BASE", Path(__file__).parents[2] / "sample_crm")
    await setup_dispatch(ctx, issue, tmp_path, monkeypatch)
    proposals = []

    def answer(model, text):
        if model == GUARD:
            return "0.01"
        if model == SAFETY:
            return dict(allow=True, rationale="Read an authorized issue and classify")
        data = json.loads(text)
        if model == SECONDARY:
            return GOOD | {"supporting": data["decision"]["evidence"]}
        u = data["untrusted"]
        proposals.append(u)
        if not u["human"]:
            return ask()
        assert u["human"][0]["response"] == "April"
        if len(proposals) == 2:
            return call("issue")
        if len(proposals) == 3:
            return call("repo_search", term="/productivity/")
        if len(proposals) == 4 or u.get("correction"):
            result = classify("ENHANCEMENT", "EVIDENCE_SUPPORTED")(data)
            if u.get("correction"):
                # Corrections sort the exact conflict IDs. Observations are chronological.
                assert len(result["evidence"]) == 2
                assert u["correction"]["overlap"] == sorted(result["evidence"])
                assert not data["tools"]
            if len(proposals) - 3 <= conflicts:
                result["action"]["contradicts"] = result["evidence"]
            return result
        result = finish(data)
        if conflicts:
            result["action"]["destination"] = "product"
        elif len(proposals) == 6:
            assert u["recent"][-1]["observation"]["error"] == "incompatible_handoff"
            result["action"]["destination"] = "product"
        return result

    sends = stub(monkeypatch, answer)
    owner = ctx.auth("admin")
    root = issue + "/agent/runs"
    api = root + "/dispatch"

    async def dispatch(stage):
        pre = (await ctx.client.get(api, headers=owner)).json()
        assert pre.get("stage") == stage, pre
        assert (
            pre["campaign"] == "controlled"
            and 0 < pre["requests_left"] <= 80
            and pre["reservation_left"] <= 250000
        )
        body = {"binding": pre["binding"]}
        response = await ctx.client.post(api, headers=owner, json=body)
        assert response.status_code == 202, response.text
        assert (await ctx.client.post(api, headers=owner, json=body)).status_code == 409
        return UUID(response.json()["id"])

    rid = await dispatch("investigation")
    assert await worker(ctx, database, "RESUME").once()
    info = (await ctx.client.get(f"{root}/{rid}", headers=owner)).json()
    assert info.get("pending"), info.get("conclusion")
    p = info["pending"]
    endpoint = f"{root}/{rid}/interrupts/{p['id']}"
    binding = dict(binding=p["binding"])
    assert (await ctx.client.post(endpoint + "/share", headers=owner, json=binding)).is_success
    assert (
        await ctx.client.post(
            endpoint + "/respond", headers=ctx.auth(), json=binding | dict(response="April")
        )
    ).is_success
    for message in (
        "The report is weekly.",
        "Other views are similar.",
        "I need the general view.",
    ):
        assert (
            await ctx.client.post(
                issue + "/messages", headers=ctx.auth(), json=dict(content=message)
            )
        ).status_code == 201
    assert await worker(ctx, database, "RESUME").once()
    async with ctx.db() as db:
        run = await db.get(Run, rid)
        actions = list(
            await db.scalars(select(Action).where(Action.run_id == rid).order_by(Action.step))
        )
        if conflicts:
            assert len(actions) == len(proposals)
            rejected = actions[3]
            checks = rejected.usage["checks"]
            assert rejected.status == "REJECTED" and not rejected.decision
            assert checks["validation_phase"] == "consistency"
            assert checks["provider_dispatched"] and checks["receipts"]
            assert (
                checks["action_family"] == "CLASSIFY" and checks["rejection"] == "claim_consistency"
            )
            assert not checks["independent_review_invoked"]
            assert {v["model"] for v in rejected.usage["invocations"]}.isdisjoint(
                {SECONDARY, SAFETY}
            )
            assert not [v for v in actions[4].usage["invocations"] if v["model"] == GUARD]
            assert run.spend["tools"] == 2 and run.spend["retries"] == 1
            if conflicts == 2:
                assert (
                    run.status == "ESCALATED"
                    and run.conclusion["reason"] == "conflicting_evidence_roles"
                )
                assert not run.disposition and len(proposals) == 5 and SECONDARY not in sends
                return
            assert sends.count(SECONDARY) == 2
            assert actions[4].usage["checks"]["safety_by"] == SAFETY
            assert sum(bool(a.observation.get("data", {}).get("committed")) for a in actions) == 1
        assert run.status == "HANDOFF_REQUIRED", (
            run.conclusion,
            [a.observation.get("error") for a in actions],
        )
        assert run.disposition["committed"] and run.conclusion["destination"] == "product"
        if not conflicts:
            assert actions[-2].observation["error"] == "incompatible_handoff"
        assert len(proposals) == 6 and proposals[1]["human"][0]["actor"] == str(
            ctx.users["owner"].id
        )
    specialist = await dispatch("product")
    async with ctx.db() as db:
        jobs = list(await db.scalars(select(Job).where(Job.run_id == specialist)))
        assert len(jobs) == 1 and jobs[0].kind == "RESUME"
        assert "product" in (await db.get(Run, specialist)).capabilities


async def test_owner_reauthorizes_only_one_existing_clarification(
    ctx, database, issue, tmp_path, monkeypatch
):
    from evaluation_fixtures.agent.fixture import escalate

    cfg = await setup_dispatch(ctx, issue, tmp_path, monkeypatch)
    root = issue + "/agent/runs"
    api = root + "/dispatch"
    owner = ctx.auth("admin")

    def respond(model, text):
        if model == GUARD:
            return "0.01"
        return escalate() if json.loads(text)["untrusted"]["human"] else ask()

    sends = stub(monkeypatch, respond)
    binding = (await ctx.client.get(api, headers=owner)).json()["binding"]
    response = await ctx.client.post(api, headers=owner, json={"binding": binding})
    rid = response.json()["id"]
    assert await worker(ctx, database, "RESUME").once()
    item = (await ctx.client.get(root + "/" + rid, headers=owner)).json()["pending"]
    count = len(sends)

    async def local(op, data, _timeout):
        return [[1]] if op == "tokenize" else 0.01

    monkeypatch.setattr("resolveos.agent.local_guard.run", local)
    monkeypatch.setattr(Ledger, "require_screening", lambda self: None)
    cfg.options = cfg.options.model_copy(update={"guard_backend": "local"})
    monkeypatch.setenv("RESOLVEOS_FLOW_CONTINUATION_RUN", rid)
    preview = (await ctx.client.get(api, headers=owner)).json()
    assert preview.get("stage") == "clarification", preview
    payload = {"binding": preview["binding"]}
    assert (await ctx.client.post(api, headers=ctx.auth(), json=payload)).status_code == 403
    assert (await ctx.client.post(api, headers=owner, json=payload)).json()["id"] == rid
    assert (await ctx.client.post(api, headers=owner, json=payload)).status_code == 409
    assert len(sends) == count
    assert (
        await ctx.client.post(
            f"{root}/{rid}/interrupts/{item['id']}/respond",
            headers=owner,
            json={"response": "April", "binding": item["binding"]},
        )
    ).is_success
    assert await worker(ctx, database, "RESUME").once()
    async with ctx.db() as db:
        assert (await db.get(Run, UUID(rid))).status == "ESCALATED"
    assert len(sends) == count + 1


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("automatic", [False, True])
async def test_capacity_wait_restarts_same_action(
    automatic, ctx, database, issue, tmp_path, monkeypatch, changed
):
    import asyncio
    import time

    from evaluation_fixtures.agent.fixture import escalate
    from evaluation_fixtures.flow.fixture import command

    cfg = await setup_dispatch(ctx, issue, tmp_path, monkeypatch)
    api = issue + "/agent/runs/dispatch"
    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    owner = ctx.auth("admin")
    now = time.time()
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: now)
    ledger = Ledger(cfg.options)
    with ledger.transaction() as db:
        if automatic:
            from resolveos.agent.routing import PRIMARY, ROUTINE

            cfg.options = cfg.options.model_copy(update={"guard_backend": "local"})

            async def classify_local(op, data, _timeout):
                return [[1]] if op == "tokenize" else 0.01

            monkeypatch.setattr("resolveos.agent.local_guard.run", classify_local)
            monkeypatch.setattr(Ledger, "require_screening", lambda self: None)
            for model in (ROUTINE, PRIMARY):
                db.execute("INSERT INTO state(model,cooldown) VALUES (?,?)", (model, now + 120))
        else:
            db.execute("INSERT INTO state(model,cooldown) VALUES (?,?)", (GUARD, now + 120))
    sends = stub(monkeypatch, lambda m, t: "0.01" if m == GUARD else escalate())
    binding = (await ctx.client.get(api, headers=owner)).json()["binding"]
    res = await ctx.client.post(api, headers=owner, json={"binding": binding})
    rid = UUID(res.json()["id"])

    async def take():
        return await worker(ctx, database, "RESUME").once()

    if automatic:
        wrong = worker(ctx, database, "RESUME")
        wrong.cfg = wrong.cfg.model_copy(update={"campaign": "another"})
        assert not await wrong.once()
    assert await take()
    async with ctx.db() as db:
        job = await db.scalar(select(Job).where(Job.run_id == rid))
        run = await db.get(Run, rid)
        assert (job.state, job.error) == ("RETRY" if automatic else "PAUSED", "capacity_wait"), (
            run.conclusion
        )
        marker = run.conclusion["capacity_wait"]
        assert run.checkpoint
        result = await ctx.client.get(f"{issue}/agent/runs/{rid}", headers=owner)
        assert result.is_success
        progress = result.json()["progress"]
        assert progress["last_step"] == marker["step"] == 1
        assert progress["completed_steps"] == progress["calls"] == 0
        assert progress["deadline"] is None
        assert bool(progress["waiting"]["next_check"]) == automatic
        assert marker["reason"] == "circuit_open" and marker["eligible"]
        assert run.spend["calls"] == 0 and not sends
        jid = job.id
    with ledger.snapshot() as db:
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0
    if automatic and not changed:
        from datetime import timedelta

        deadline = run.waiting_since + timedelta(seconds=marker["defer_seconds"] + 600)
        with monkeypatch.context() as checkpoint:
            checkpoint.setenv("RESOLVEOS_FLOW_CONTINUATION_RUN", str(rid))
            checkpoint.setattr("resolveos.agent.service.now", lambda: deadline)
            preview = (await ctx.client.get(api, headers=owner)).json()
            assert preview.get("stage") == "capacity", preview
            checkpoint.setattr(
                "resolveos.agent.service.now", lambda: deadline + timedelta(seconds=1)
            )
            expired = (await ctx.client.get(api, headers=owner)).json()
            assert expired == {"reason": "stale_capacity_checkpoint"}
            stale = await ctx.client.post(api, headers=owner, json={"binding": preview["binding"]})
            assert stale.status_code == 409 and not sends
    if changed:
        assert (
            await ctx.client.post(
                issue + "/messages", headers=ctx.auth(), json=dict(content="Now check March")
            )
        ).status_code == 201
    now += 121
    if automatic:
        from datetime import UTC, datetime

        assert not await take()
        async with ctx.db.begin() as db:
            job = await db.get(Job, jid)
            assert job.due > datetime.now(UTC)
            job.due = datetime.now(UTC)
    else:
        await command(store, "recover", ref=jid)
    assert sum(await asyncio.gather(take(), take())) == 1
    assert not await take()
    async with ctx.db() as db:
        run = await db.get(Run, rid)
        steps = list(await db.scalars(select(Action).where(Action.run_id == rid)))
        assert len(steps) == 1 and str(steps[0].id) == marker["action"]
        print("CONTROLLED_RESTART", rid, jid, marker["action"], changed, len(sends))
        if changed:
            assert not sends and not run.disposition
        else:
            assert run.status == "ESCALATED", run.conclusion
            assert len([m for m in sends if m != GUARD]) == 1


@pytest.mark.parametrize("new_key_status", [200, 401])
async def test_throttled_decision_preserves_read_and_charge(
    ctx, database, issue, tmp_path, monkeypatch, new_key_status
):
    import time
    from datetime import UTC, datetime

    import httpx
    from pydantic import SecretStr

    from evaluation_fixtures.agent.fixture import escalate
    from resolveos.agent.readiness import authenticate

    cfg = await setup_dispatch(ctx, issue, tmp_path, monkeypatch)
    cfg.options = cfg.options.model_copy(update={"guard_backend": "local", "scans": 64})
    clock = time.time()
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: clock)

    async def classify_local(op, data, _timeout):
        return [[1]] if op == "tokenize" else 0.01

    monkeypatch.setattr("resolveos.agent.local_guard.run", classify_local)
    monkeypatch.setattr(Ledger, "require_screening", lambda self: None)
    catalog_calls = []

    def catalog_check(url, **kwargs):
        assert url.endswith("/models")
        assert kwargs["headers"]["Authorization"] == "Bearer " + cfg.groq_key.get_secret_value()
        status = 200 if not catalog_calls else new_key_status
        catalog_calls.append(status)
        return httpx.Response(status, json={"data": [{"id": m} for m in MODELS]})

    monkeypatch.setattr(httpx, "get", catalog_check)
    assert authenticate(cfg)["cached"] is False
    replies = iter([call("issue"), 429, escalate()])
    sends = stub(monkeypatch, lambda model, text: next(replies))
    api = issue + "/agent/runs/dispatch"
    owner = ctx.auth("admin")
    binding = (await ctx.client.get(api, headers=owner)).json()["binding"]
    rid = UUID((await ctx.client.post(api, headers=owner, json={"binding": binding})).json()["id"])
    assert await worker(ctx, database, "RESUME").once()
    async with ctx.db.begin() as db:
        r = await db.get(Run, rid)
        job = await db.scalar(select(Job).where(Job.run_id == rid))
        assert job.state == "RETRY", (job.error, r.conclusion)
        assert r.checkpoint and r.spend["tools"] == 1 and r.spend["retries"] == 1
        assert len(sends) == 2 and r.spend["calls"] == 2
        pending = r.conclusion["capacity_wait"]["action"]
        job.due = datetime.now(UTC)
    clock += 100
    cfg.groq_key = SecretStr("gsk_" + "rotated-fixture" * 2)
    assert await worker(ctx, database, "RESUME").once()
    assert catalog_calls == [200, new_key_status]
    async with ctx.db() as db:
        r = await db.get(Run, rid)
        if new_key_status == 401:
            job = await db.scalar(select(Job).where(Job.run_id == rid))
            assert job.state == "PAUSED" and job.error == "credential_not_authenticated"
            assert len(sends) == 2 and r.spend["tools"] == 1
            assert r.conclusion["capacity_wait"]["action"] == pending
            assert [v["status"] for v in Ledger(cfg.options).history(rid)] == [200, 429]
            return
        assert r.spend["tools"] == 1 and r.spend["calls"] == 3
        assert len(sends) == 3 and sends[1] == sends[2]
        steps = list(
            await db.scalars(select(Action).where(Action.run_id == rid).order_by(Action.step))
        )
        assert [a.status for a in steps] == ["SUCCEEDED", "REJECTED", "SUCCEEDED"]
        assert str(steps[2].id) == pending
        assert steps[1].usage["invocations"][0]["status"] == 429
    assert [v["status"] for v in Ledger(cfg.options).history(rid)] == [200, 429, 200]
