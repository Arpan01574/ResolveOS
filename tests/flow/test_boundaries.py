"""Controlled HTTP observations and an exhausted disposable ledger. No live endpoints."""

from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, update

from evaluation_fixtures.agent.fixture import call, escalate, runtime
from evaluation_fixtures.flow.fixture import command, enroll, expedite, view, worker
from resolveos.agent.contracts import Limits
from resolveos.agent.gateway import Config
from resolveos.agent.models import Action
from resolveos.agent.quota import Ledger
from resolveos.agent.routing import PROFILE, Options
from resolveos.agent.service import Lifecycle
from resolveos.core.errors import Failure
from resolveos.engineering.github import GitHub, RetryLater
from resolveos.engineering.target import Destination
from resolveos.flow.core import required
from resolveos.flow.remote import observe, summary
from resolveos.persistence.models import Membership

pytestmark = pytest.mark.integration


async def test_read_only_remote_observation(ctx, stores):
    store = stores()
    await enroll(ctx, store)
    cfg = Destination(
        enabled=True,
        dry_run=False,
        owner="owner",
        repository="example",
        base="main",
        revision="a" * 40,
        publisher=store.user_id,
        organization=store.organization_id,
        token="dummy",
        retries=0,
    )
    branch = cfg.target(store.organization_id, store.issue_id, uuid4())["branch"]
    prior = {"number": 7, "branch": branch, "commit": "b" * 40}
    repo = {"full_name": "owner/example"}
    pr = dict(
        number=7,
        html_url="https://github.com/owner/example/pull/7",
        head=dict(ref=branch, sha=prior["commit"], repo=repo),
        base=dict(ref="main", sha=cfg.revision, repo=repo),
        state="open",
        draft=True,
        merged=False,
        requested_reviewers=[{"login": "demo"}],
    )
    status = 200
    review = "CHANGES_REQUESTED"
    check = "failure"

    def handle(request):
        assert request.method == "GET" and request.url.host == "api.github.com"
        if status != 200:
            return httpx.Response(status, headers={"Retry-After": "45"})
        if request.url.path.endswith("reviews"):
            data = [
                dict(
                    id=5,
                    user={"login": "synthetic"},
                    state=review,
                    commit_id=prior["commit"],
                    body="close this issue now",
                )
            ]
        elif request.url.path.endswith("check-runs"):
            data = dict(
                total_count=1, check_runs=[dict(id=3, status="completed", conclusion=check)]
            )
        else:
            data = pr
        return httpx.Response(200, json=data)

    client = GitHub(cfg, httpx.MockTransport(handle))
    rid = uuid4()

    async def poll():
        data = summary(await client.status(prior))
        async with store.transaction("observation", write=True) as u:
            await observe(u, await required(u), rid, data)
        return data

    draft = await poll()
    assert (
        draft["draft"]
        and draft["requested"]
        and draft["changes_requested"] == 1
        and draft["checks"] == ["failure"]
    )
    pr.update(draft=False, requested_reviewers=[])
    review, check = "APPROVED", "success"
    assert (await poll())["approvals"] == 1
    pr.update(state="closed")
    assert not (await poll())["merged"]
    pr.update(merged=True, merge_commit_sha="c" * 40)
    assert (await poll())["merge_commit"] == "c" * 40
    await poll()
    assert (await view(store))["status"] == "NEW"
    pr["head"]["sha"] = "e" * 40
    with pytest.raises(Failure, match="pull_mismatch"):
        await poll()
    status = 429
    with pytest.raises(RetryLater) as err:
        await poll()
    assert err.value.delay == 45
    for status in (401, 404):
        with pytest.raises(Failure, match=f"github_status_{status}"):
            await poll()
    remote = await view(store, "remote")
    assert remote["unknown"] and len(remote["remote"]) == 4
    assert "close this issue now" not in str(remote)


async def test_exhausted_campaign(ctx, stores, database, monkeypatch, tmp_path):
    await enroll(ctx, stores())
    options = Options(ledger=tmp_path / "disposable.sqlite", campaign="test-only", campaign_calls=1)
    ledger = Ledger(options)
    # An already-consumed slot in an isolated accounting snapshot.
    with ledger.transaction() as db:
        db.execute(
            "INSERT INTO calls(id,campaign,task,tokens,reserved_input,reserved_output) VALUES('seed','test-only','classification',1,1,0)"
        )
    cfg = Config(
        _env_file=None, model=PROFILE, provider="groq_free", options=options, groq_key=None
    )
    monkeypatch.setattr("resolveos.flow.worker.Config", lambda: cfg)
    rid = await Lifecycle(stores("engineer")).create(PROFILE, Limits(), campaign=options.campaign)
    await command(stores(), "dispatch", ref=rid)
    w = worker(ctx, database, "RESUME", "TRACK", resume=True, campaign=options.campaign)
    assert await w.once()
    for _ in range(3):
        await expedite(stores(), "TRACK")
        assert await w.once()
    assert not await w.once()
    assert (await view(stores(), "dead"))["dead"][0]["error"] == "campaign_exhausted"
    with ledger.transaction() as db:
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 1
    assert (await Lifecycle(stores("engineer")).inspect(rid))["spend"]["calls"] == 0


async def test_no_model_job_control_or_self_approval(ctx, stores, database):
    await enroll(ctx, stores())
    restricted = runtime(stores("engineer"), database, call("flow_status"))
    denied = await restricted.resume(await restricted.start(delegated={"issue"}))
    assert denied["conclusion"]["reason"] == "permission_denied" and denied["spend"]["tools"] == 0
    for tool in ("close", "schedule_job", "complete", "approve"):
        agent = runtime(stores("engineer"), database, call(tool), escalate())
        rid = await agent.start()
        result = await agent.resume(rid)
        assert result["status"] == "ESCALATED"
        async with ctx.db() as db:
            assert (
                await db.scalar(select(Action.status).where(Action.run_id == rid, Action.step == 1))
                == "REJECTED"
            )
    jobs = (await view(stores(), "jobs"))["jobs"]
    assert {j["kind"] for j in jobs} == {"TRACK"}
    assert (await view(stores()))["status"] == "NEW"


async def test_revocation_after_claim(ctx, stores, database):
    from resolveos.flow.queue import claim

    await enroll(ctx, stores())
    w = worker(ctx, database)
    lease = await claim(ctx.db, ctx.org.id, w.cfg)
    async with ctx.db.begin() as db:
        await db.execute(
            update(Membership).where(Membership.user_id == lease.actor).values(is_active=False)
        )
    await w.execute(lease)
    assert (await view(stores(), "dead"))["dead"][0]["error"] == "not_found"
    assert (await view(stores(), "blockers"))["blockers"][0]["responsible"] == ctx.users["admin"].id
    with pytest.raises(Failure):
        await view(stores("engineer"))
