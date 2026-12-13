"""B. Both messages remain attributable after selecting an access boundary."""

import pytest

from evaluation_fixtures.agent.fixture import call, finish
from evaluation_fixtures.product.fixture import (
    ALL,
    ASSIGNED,
    DOWNLOAD,
    drive,
    position,
    propose,
    requirement,
    review,
    sections,
    start,
    target,
)
from resolveos.agent.models import Run
from resolveos.memory.store import Unit
from resolveos.product.contracts import Edit, Release
from resolveos.product.models import Resolution
from resolveos.product.repository import get
from resolveos.product.revisions import save
from resolveos.product.tickets import release

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("usage")]


async def test_scope_decision(ctx, database, monkeypatch):
    c = await start(ctx, database, DOWNLOAD)
    a = await c.message("stake", ALL)
    b = await c.message("admin", ASSIGNED)
    positions = [position(a, "expanded"), position(b), position(b)]

    def draft(data):
        source = data["untrusted"]["recent"][-1]["id"]
        content = sections(b, source, download=True)
        content["requirements"]["report"].update(statement=ALL, access="expanded", sources=[a, b])
        return call(
            "product_edit",
            expected=0,
            reason="Compare scope",
            sections=content,
            positions=positions,
        )

    def repeat(data):
        assert "resolve_conflicts" in data["untrusted"]["product"]["blockers"]
        return call("product_inspect", view="conflicts")

    await drive(c, call("repo_metadata"), draft, review, repeat, finish)
    assert not (await c.view("approvals"))["reviews"]
    pairs = (await c.view("conflicts"))["conflicts"]
    assert len(pairs) == 1 and {p["statement"] for p in pairs[0]["positions"]} == {ALL, ASSIGNED}
    assert len({p["actor"] for p in pairs[0]["positions"]}) == 2
    selected = next(p["id"] for p in pairs[0]["positions"] if p["message"] == b)
    payload = dict(
        expected=1,
        conflict=pairs[0]["id"],
        selected=selected,
        reason="Preserve assignments",
        replacement=requirement(b, True),
    )

    async def decide(role):
        return await ctx.client.post(
            c.path + "/product/resolve", headers=ctx.auth(role), json=payload
        )

    assert (await decide("stake")).status_code == 403
    insert = Unit.insert

    async def fail(u, item):
        if isinstance(item, Resolution):
            raise RuntimeError("before conflict commit")
        return await insert(u, item)

    with monkeypatch.context() as mp:
        mp.setattr(Unit, "insert", fail)
        assert (await decide("admin")).status_code == 500
    assert (await c.view())["number"] == 1
    response = await decide("admin")
    assert response.status_code == 200, response.text
    assert (await c.view("compare", base=1))["changes"]["resolved"] == [pairs[0]["id"]]
    assert (await c.view("requirement", number=1, key="report"))["requirement"][
        "access"
    ] == "expanded"
    assert (await c.view("requirement", key="report"))["requirement"]["access"] == "assigned_only"
    c.run = await c.agent.start(product=True)
    await drive(c, review)
    assert (await c.decide()).status_code == 200
    await drive(c, propose, finish)
    await release(
        c.store(),
        Release(**target(await c.view()), plan=(await c.view("plans"))["plans"][0]["plan"]),
    )
    assert ALL not in str(await c.view("tickets"))
    assert (await c.view("handoff"))["ready"]
    assert (await c.view("conflicts"))["conflicts"][0]["selected"] == selected


async def test_distinct_populations_and_explicit_dispute(ctx, database):
    c = await start(ctx, database, DOWNLOAD)
    a = await c.message("stake", "Supervisors need department reports.")
    b = await c.message("admin", ASSIGNED)

    def draft(data):
        proof = data["untrusted"]["recent"][-1]["id"]
        return call(
            "product_edit",
            expected=0,
            reason="Two populations",
            sections=sections(b, proof, download=True),
            positions=[position(a, "department", "supervisor"), position(b)],
        )

    await drive(c, call("repo_metadata"), draft, finish)
    assert not (await c.view())["conflicts"]
    refs = list((await c.view("document"))["document"]["positions"])
    async with c.store().transaction("flag", write=True) as u:
        await save(
            u,
            await get(u, Run, c.run),
            Edit(
                expected=1,
                sections={},
                reason="Possible authority overlap",
                possible_conflicts=[refs, refs],
            ),
        )
    assert len((await c.view())["conflicts"]) == 1
