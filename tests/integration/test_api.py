import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import text

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.domain.schemas import Assignment, NewUser, OrganizationInput
from resolveos.services.organizations import bootstrap, provision

pytestmark = pytest.mark.integration


async def test_profile(ctx):
    assert (await ctx.client.get("/health/ready")).status_code == 200
    assert (await ctx.client.get("/health/live")).status_code == 200
    email = ctx.users["owner"].email
    response = await ctx.client.post(
        "/api/v1/auth/login", json={"email": email.upper(), "password": ctx.password}
    )
    assert response.status_code == 200
    token = response.json()
    assert token["expires_in"] == 900 and token["token_type"] == "bearer"
    me = await ctx.client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer " + token["access_token"]}
    )
    assert me.json() == {
        "email": email,
        "id": str(ctx.users["owner"].id),
        "full_name": "owner",
        "memberships": [{"role": "REQUESTER", "organization_id": str(ctx.org.id)}],
    }


async def test_history(ctx, issue):
    owner = ctx.auth()
    initial = (await ctx.client.get(issue, headers=owner)).json()
    assert (initial["status"], initial["classification"], initial["version"]) == (
        "NEW",
        "UNKNOWN",
        1,
    )
    response = await ctx.client.post(
        issue + "/messages", headers=ctx.auth("stake"), json={"content": "Next"}
    )
    assert response.status_code == 201
    assert response.json()["actor_user_id"] == str(ctx.users["stake"].id)
    rows = (await ctx.client.get(issue + "/messages", headers=owner)).json()
    assert [r["content"] for r in rows] == ["  Unclear totals\n", "Next"]
    assert (
        await ctx.client.get(issue + "/messages?limit=1&offset=1", headers=owner)
    ).json() == rows[1:]
    events = (await ctx.client.get(issue + "/events", headers=ctx.auth("engineer"))).json()
    assert [e["event_type"] for e in events] == ["ISSUE_CREATED", "MESSAGE_ADDED"]
    assert events[1]["request_id"] == response.headers["x-request-id"]
    assert "Next" not in str(events)
    assert (
        await ctx.client.get(issue + "/events?limit=1", headers=ctx.auth("admin"))
    ).json() == events[:1]
    after = (await ctx.client.get(issue, headers=owner)).json()
    assert after["version"] == 2 and after["updated_at"] > initial["updated_at"]


async def test_pagination(ctx, issue):
    for n in range(3):
        response = await ctx.client.post(
            ctx.path, headers=ctx.auth(), json={"title": str(n), "problem_statement": "Ordered"}
        )
        assert response.status_code == 201
    page = await ctx.client.get(ctx.path + "?limit=2&offset=1", headers=ctx.auth("stake"))
    assert [item["title"] for item in page.json()] == ["1", "0"]
    assert (await ctx.client.get(ctx.path + "?limit=101", headers=ctx.auth())).status_code == 422
    assert (await ctx.client.get(ctx.path + "/broken", headers=ctx.auth())).status_code == 422
    assert (
        await ctx.client.get(ctx.path + "/" + str(uuid4()), headers=ctx.auth())
    ).status_code == 404


async def test_concurrency(ctx, issue):
    responses = await asyncio.gather(
        *(
            ctx.client.post(issue + "/messages", headers=ctx.auth(), json={"content": str(i)})
            for i in range(8)
        )
    )
    assert [r.status_code for r in responses] == [201] * 8
    assert (await ctx.client.get(issue, headers=ctx.auth())).json()["version"] == 9
    for kind in ("events", "messages"):
        rows = (await ctx.client.get(issue + "/" + kind, headers=ctx.auth("engineer"))).json()
        assert [r["sequence_number"] for r in rows] == list(range(1, 10))


async def test_provisioning(ctx):
    data = OrganizationInput(slug=uuid4().hex, name="West")
    admin = NewUser(email=data.slug + "@example.org", full_name="A", password=ctx.password)
    async with ctx.db.begin() as db:
        org_id = await bootstrap(db, data, admin)
        assignment = Assignment(
            organization_id=org_id, email=ctx.users["owner"].email, role=Role.ENGINEER
        )
        await provision(db, assignment, None)
    with pytest.raises(Failure, match="membership_exists"):
        async with ctx.db.begin() as db:
            await provision(db, assignment, None)
    me = await ctx.client.get("/api/v1/auth/me", headers=ctx.auth())
    assert {m["role"] for m in me.json()["memberships"]} == {"REQUESTER", "ENGINEER"}
    with pytest.raises(Failure, match="email_conflict"):
        async with ctx.db.begin() as db:
            await bootstrap(db, OrganizationInput(slug="should-rollback", name="Y"), admin)
    async with ctx.db() as db:
        assert not await db.scalar(
            text("SELECT count(*) FROM organizations WHERE slug='should-rollback'")
        )
