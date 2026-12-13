from uuid import UUID

import pytest
from sqlalchemy import update

from evaluation_fixtures.agent.fixture import ask, call, runtime
from evaluation_fixtures.flow.fixture import enroll, verify
from evaluation_fixtures.product.fixture import ready, start, target
from resolveos.memory.store import Store
from resolveos.persistence.models import Membership
from resolveos.product.contracts import Target
from resolveos.product.governance import disclose
from resolveos.ui.client import Broker, Problem

pytestmark = pytest.mark.integration


async def test_disclosure_bound_projection(ctx, database):
    p = await start(ctx, database, reviewer="stake")
    await ready(p)
    path = ctx.path.removesuffix("/issues") + "/workspace/issues"

    async def queue(actor):
        r = await ctx.client.get(path, headers=ctx.auth(actor), params={"pending": True})
        assert r.is_success, r.text
        return r.json()

    assert (await queue("admin"))["pending"] == 1
    for role in ("owner", "stake"):
        assert not (await queue(role))["items"]
    await disclose(p.store(), Target(**target(await p.view())))
    assert (await queue("stake"))["items"][0]["waiting"] == "PRD"
    assert (await p.decide(role="stake")).is_success
    assert not (await queue("stake"))["items"]


async def test_offline_response_and_replay(ctx, database, issue):
    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    rt = runtime(store, database, call("conversation"), ask())
    rid = await rt.start()
    state = await rt.resume(rid)
    p = state["pending"]
    path = f"{issue}/agent/runs/{rid}/interrupts/{p['id']}/respond?resume=false"
    answer = dict(choice="ANSWER", response="Only last Friday", binding=p["binding"])
    assert (await ctx.client.post(path, json=answer, headers=ctx.auth("owner"))).status_code == 404
    result = await ctx.client.post(path, json=answer, headers=ctx.auth("admin"))
    assert result.is_success and result.json()["pending"] is None
    assert result.json()["spend"]["calls"] == state["spend"]["calls"]
    assert (await ctx.client.post(path, json=answer, headers=ctx.auth("admin"))).status_code == 409
    messages = await ctx.client.get(issue + "/messages", headers=ctx.auth())
    assert [x["content"] for x in messages.json()].count(answer["response"]) == 1


async def test_delivery_view(ctx, issue):
    store = Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store)
    await verify(store)
    path = issue + "/flow?view=validation"
    staff = (await ctx.client.get(path, headers=ctx.auth("engineer"))).json()
    assert staff["verification"]["outcome"] == "PASSED"
    assert staff["receipt"]["environment"] == "synthetic"
    assert set((await ctx.client.get(path, headers=ctx.auth())).json()) == {
        "binding",
        "request",
        "feedback",
    }


async def test_server_session_revocation(ctx, issue):
    import httpx

    app = ctx.client._transport.app
    broker = Broker(transport=httpx.ASGITransport(app=app))
    async with broker.http:
        one, _ = await broker.login(ctx.users["owner"].email, ctx.password)
        two, _ = await broker.login(ctx.users["peer"].email, ctx.password)
        assert one != two and broker.current(one).token != broker.current(two).token
        assert (await broker.request(one, issue))["version"] == 1
        with pytest.raises(Problem) as denied:
            await broker.request(two, issue)
        assert denied.value.status == 404
        async with ctx.db.begin() as db:
            await db.execute(
                update(Membership)
                .where(
                    Membership.user_id == ctx.users["owner"].id,
                    Membership.organization_id == ctx.org.id,
                )
                .values(is_active=False)
            )
        with pytest.raises(Problem) as revoked:
            await broker.request(one, issue + "/messages", dict(content="must not persist"))
        assert revoked.value.status == 404
        assert not (await broker.profile(one)).memberships
        broker.sessions[two].expires = 0
        with pytest.raises(Problem) as expired:
            await broker.profile(two)
        assert expired.value.status == 401 and not broker.current(two)


async def test_paged_filters(ctx):
    root = ctx.path.removesuffix("/issues") + "/workspace/issues"
    for name in ("One 10%", "Only", "Two"):
        assert (
            await ctx.client.post(
                ctx.path, headers=ctx.auth(), json={"title": name, "problem_statement": name}
            )
        ).is_success
    data = (
        await ctx.client.get(
            root,
            headers=ctx.auth(),
            params={
                "state": "NEW",
                "classification": "UNKNOWN",
                "sort": "title",
                "offset": 1,
                "limit": 1,
            },
        )
    ).json()
    assert data["total"] == 3 and data["items"][0]["title"] == "Only"
    assert (await ctx.client.get(root, headers=ctx.auth(), params={"search": "%"})).json()[
        "total"
    ] == 1
