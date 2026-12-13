from uuid import uuid4

import pytest

pytestmark = pytest.mark.integration


async def test_scope(ctx, issue):
    root = ctx.path.removesuffix("/issues") + "/workspace"
    for actor, count, team in (
        ("owner", 1, False),
        ("peer", 0, False),
        ("stake", 1, False),
        ("engineer", 1, True),
        ("admin", 1, True),
    ):
        headers = ctx.auth(actor)
        d = (await ctx.client.get(root, headers=headers)).json()
        assert d["name"] == "North" and bool(d["members"]) is team
        assert all(
            set(m) == {"id", "role", "name"} and m["name"] != "outside" for m in d["members"]
        )
        r = await ctx.client.get(root + "/issues", headers=headers)
        assert r.status_code == 200, r.text
        assert r.json()["total"] == count and r.json()["pending"] == 0
    for path in (root, root + "/issues"):
        assert (await ctx.client.get(path)).status_code == 401
        assert (await ctx.client.get(path, headers=ctx.auth("outside"))).status_code == 404
    assert not (
        await ctx.client.get(root + "/issues", params={"issue": str(uuid4())}, headers=ctx.auth())
    ).json()["items"]


async def test_recall(ctx, issue):
    for actor, expected in (("peer", 404), ("outside", 404), ("owner", 200)):
        r = await ctx.client.post(
            issue + "/knowledge",
            headers=ctx.auth(actor),
            json={"query": "totals", "mode": "lexical"},
        )
        assert r.status_code == expected, r.text
        if expected == 200:
            assert any("totals" in h["body"] for h in r.json()["hits"])
