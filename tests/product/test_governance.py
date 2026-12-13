"""Synthetic product contracts with authenticated actors and concurrent requests."""

import asyncio

import pytest
from sqlalchemy import update

from evaluation_fixtures.agent.fixture import call, finish
from evaluation_fixtures.product.fixture import drive, plan, propose, ready, review, start, target
from resolveos.agent.models import Progress, Run
from resolveos.core.errors import Failure
from resolveos.memory.store import Unit
from resolveos.persistence.models import Membership
from resolveos.product.contracts import Assignment, Edit, Proposal, Release, Target
from resolveos.product.governance import disclose
from resolveos.product.models import Decision, Dependency, Plan, Revision, Ticket
from resolveos.product.repository import get
from resolveos.product.revisions import appoint, save
from resolveos.product.tickets import propose as validate
from resolveos.product.tickets import release

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("usage")]


async def test_concurrent_approval_and_tickets(ctx, database):
    c = await start(ctx, database)
    p = await ready(c)
    results = await asyncio.gather(c.decide(pending=p), c.decide(pending=p))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    assert len((await c.view("approvals"))["reviews"]) == 1
    await drive(c, propose, finish)
    item = (await c.view("plans"))["plans"][0]
    data = Release(**target(await c.view()), plan=item["plan"])
    a, b = await asyncio.gather(release(c.store(), data), release(c.store(), data))
    assert a == b and len(a) == 2 and len((await c.view("tickets"))["tickets"]) == 2
    assert (await ctx.client.get(c.path, headers=ctx.auth())).json()["status"] == "NEW"


async def modify(c, number, reason="Updated wording"):
    async with c.store().transaction("revise", write=True) as u:
        return await save(
            u,
            await get(u, Run, c.run),
            Edit(expected=number, sections={"questions": [reason]}, reason=reason),
        )


async def test_approved_evolution(ctx, database):
    c = await start(ctx, database)
    old = await ready(c)
    await c.decide()
    await drive(c, propose, finish)
    v1 = await c.view("document")
    data = Release(**target(v1), plan=(await c.view("plans"))["plans"][0]["plan"])
    old_ids = await release(c.store(), data)
    new = await c.message("stake", "Require a visible confirmation before saving prefilled fields.")
    requirements = v1["document"]["sections"]["requirements"]
    requirements["report"]["sources"].append(new)
    requirements["report"]["criteria"]["visible"]["then"] = (
        "Confirmation appears before any prefilled field is saved"
    )
    c.run = await c.agent.start(product=True)
    await drive(
        c,
        call(
            "product_edit",
            expected=1,
            reason="Stakeholder correction",
            sections={"requirements": requirements},
        ),
        review,
    )
    assert (await c.view("approvals", number=1))["reviews"][0]["status"] == "APPROVE"
    assert (await c.view("document", number=1))["document"]["sections"]["requirements"]["report"][
        "sources"
    ] != requirements["report"]["sources"]
    assert (await c.view("document"))["document"]["previous_approval"]
    delta = await c.view("compare", base=1)
    assert delta["changes"]["criteria"] == {"report": ["visible"]} and len(delta["impact"]) == 2
    with pytest.raises(Failure, match="stale_revision"):
        await release(c.store(), data)
    pending = (await c.agent.inspect(c.run))["pending"]
    assert (await c.decide(pending=pending | {"binding": old["binding"]})).status_code == 409
    assert (await c.decide()).status_code == 200

    def amended(data):
        work = plan(data["untrusted"]["product"])
        work["tickets"]["build"]["scope"] = "Require confirmation for prefilled assigned fields"
        return call("ticket_plan", **work)

    await drive(c, amended, finish)
    new_batch = Release(**target(await c.view()), plan=(await c.view("plans"))["plans"][0]["plan"])
    with pytest.raises(Failure, match="reconcile_previous_tickets"):
        await release(c.store(), new_batch)
    new_ids = await release(
        c.store(), new_batch.model_copy(update={"reconcile": list(old_ids.values())})
    )
    assert set(old_ids.values()).isdisjoint(new_ids.values())
    assert len((await c.view("tickets", number=1))["tickets"]) == 2


@pytest.mark.parametrize("choice", ["REJECT", "REQUEST_CHANGES", "REQUEST_INFORMATION"])
async def test_negative_decisions(ctx, database, choice):
    c = await start(ctx, database)
    p = await ready(c)
    assert (await c.decide(choice)).status_code == 200
    assert (await c.decide(pending=p)).status_code == 409
    assert (await c.view())["state"] == choice
    with pytest.raises(Failure, match="approval_required"):
        await release(c.store(), Release(**target(await c.view()), plan="0" * 64))
    if choice == "REQUEST_CHANGES":
        await drive(
            c,
            call(
                "product_edit",
                expected=1,
                reason="Clarify prerequisites",
                sections={"questions": ["Which cases need human intervention?"]},
            ),
            finish,
        )
        assert (await c.view())["number"] == 2


async def test_stale_and_concurrent_edit(ctx, database):
    c = await start(ctx, database)
    await ready(c)
    results = await asyncio.gather(
        modify(c, 1), modify(c, 1, "Another user change"), return_exceptions=True
    )
    assert sum(isinstance(x, Revision) for x in results) == 1
    assert any(isinstance(x, Failure) and x.code == "stale_revision" for x in results)
    assert (await c.decide()).status_code == 409
    assert not (await c.view("approvals"))["reviews"]
    await c.agent.cancel(c.run)
    assert (await c.view("approvals", number=1))["reviews"][0]["status"] == "CANCELLED"


async def test_current_reviewer_and_authorization(ctx, database):
    c = await start(ctx, database, reviewer="stake")
    p = await ready(c)
    for name in ("owner", "admin", "engineer", "stake"):
        assert (await c.decide(role=name, pending=p)).status_code == 403
    await disclose(c.store(), Target(**target(await c.view())))
    assert (await c.view("approvals", role="stake"))["reviews"][0]["binding"] == p["binding"]
    async with ctx.db.begin() as session:
        await session.execute(
            update(Membership)
            .where(
                Membership.organization_id == ctx.org.id,
                Membership.user_id == ctx.users["stake"].id,
            )
            .values(is_active=False)
        )
    assert (await c.decide(role="stake")).status_code in {403, 404}
    await appoint(c.store("admin"), Assignment(reviewer=ctx.users["admin"].id))
    assert (await c.decide(pending=p)).status_code == 403


async def test_revoked_after_approval(ctx, database):
    c = await start(ctx, database)
    await ready(c)
    assert (await c.decide()).status_code == 200
    await drive(c, propose, finish)
    x = Release(**target(await c.view()), plan=(await c.view("plans"))["plans"][0]["plan"])
    await appoint(c.store("admin"), Assignment(reviewer=None))
    with pytest.raises(Failure, match="reviewer_required"):
        await release(c.store(), x)


async def test_plan_rollback_and_invalid_graph(ctx, database, monkeypatch):
    c = await start(ctx, database)
    await ready(c)
    state = await c.view()

    async def submit(x):
        async with c.store().transaction("test_proposal", write=True) as u:
            return await validate(u, await get(u, Run, c.run), Proposal.model_validate(x))

    with pytest.raises(Failure, match="approval_required"):
        await submit(plan(state))
    await c.decide()
    with pytest.raises(Failure, match="dependency_cycle"):
        await submit(plan(state, cycle=True))
    for key, value in [
        ("depends", ["build"]),
        ("depends", ["other-tenant"]),
        ("coverage", {"report": ["invented"]}),
    ]:
        x = plan(state)
        x["tickets"]["build"][key] = value
        with pytest.raises(Failure):
            await submit(x)
    for kind in (Plan, Ticket, Dependency, "ENGINEERING_TICKETS_CREATED"):
        insert = Unit.insert

        async def crash(u, item, kind=kind, insert=insert):
            row = await insert(u, item)
            if type(item) is kind or (isinstance(item, Progress) and item.kind == kind):
                raise RuntimeError("injected failure")
            return row

        with monkeypatch.context() as mp:
            mp.setattr(Unit, "insert", crash)
            with pytest.raises(RuntimeError, match="injected failure"):
                proposal = await submit(plan(state))
                await release(c.store(), Release(**target(state), plan=proposal["plan"]))
        if kind is Plan:
            assert not (await c.view("plans"))["plans"]
        assert not (await c.view("tickets"))["tickets"]
    result = await submit(plan(state))
    assert len(await release(c.store(), Release(**target(state), plan=result["plan"]))) == 2


async def test_decision_and_revision_rollback(ctx, database, monkeypatch):
    c = await start(ctx, database)
    await ready(c)
    insert = Unit.insert

    async def interrupt(u, item):
        row = await insert(u, item)
        if isinstance(item, (Decision, Revision)):
            raise RuntimeError("database interrupted")
        return row

    with monkeypatch.context() as mp:
        mp.setattr(Unit, "insert", interrupt)
        with pytest.raises(RuntimeError, match="database interrupted"):
            await modify(c, 1)
        assert (await c.decide()).status_code == 500
    assert (await c.view())["number"] == 1 and (await c.view("approvals"))["reviews"][0][
        "status"
    ] == "PENDING"
    assert (await c.decide()).status_code == 200
