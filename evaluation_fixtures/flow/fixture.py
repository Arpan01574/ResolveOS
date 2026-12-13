"""Synthetic reporting, actor and delivery evidence for disposable issues."""

from uuid import UUID

from pydantic import RootModel
from sqlalchemy import func, update

from resolveos.flow.contracts import Command, Inspect, Settings
from resolveos.flow.models import Job
from resolveos.flow.service import execute
from resolveos.flow.views import inspect
from resolveos.flow.worker import Worker
from resolveos.memory.store import Store


async def command(store, action, reason="Synthetic operations review", **data):
    return await execute(
        store, RootModel[Command].model_validate(dict(action=action, reason=reason, **data)).root
    )


async def view(store, name="progress"):
    return await inspect(store, Inspect(view=name, limit=100))


async def enroll(ctx, store, role="engineer"):
    return await command(store, "enroll", owner=ctx.users[role].id)


async def report(ctx, text="Unclear totals", role="owner"):
    r = await ctx.client.post(ctx.path, headers=ctx.auth(role), json={"problem_statement": text})
    assert r.status_code == 201, r.text
    return Store(ctx.db, ctx.org.id, ctx.users["admin"].id, UUID(r.json()["id"]))


def worker(ctx, database, *kinds, provider=None, **kwargs):
    return Worker(
        ctx.db,
        ctx.org.id,
        database,
        Settings(enabled=set(kinds or ["TRACK"]), **kwargs),
        provider=provider,
    )


async def expedite(store, kind):
    async with store.sessions.begin() as db:
        await db.execute(
            update(Job)
            .where(
                Job.issue_id == store.issue_id,
                Job.kind == kind,
                Job.state.in_(("RETRY", "PENDING")),
            )
            .values(due=func.clock_timestamp())
        )


async def delivery(store, kind="OPERATIONAL"):
    target = await command(
        store,
        "target",
        kind=kind,
        expected="Reproduce totals for the selected period",
        observed="Old report was unclear",
        population="Report readers",
        scope="Reporting guide",
    )
    receipt = dict(target=target["target"], environment="synthetic", artifact="f" * 64)
    proof = await command(store, "attest", purpose="delivery", **receipt)
    delivered = await command(store, "deliver", **receipt, **proof)
    return delivered["binding"], receipt


async def verify(store, outcome="PASSED", kind="OPERATIONAL"):
    binding, receipt = await delivery(store, kind)
    check = await command(store, "attest", purpose="expected", **receipt)
    result = await command(
        store,
        "validate",
        binding=binding,
        checks=dict(expected=dict(outcome=outcome, method="Manual reproduction", **check)),
    )
    assert result["outcome"] == ("PASSED" if outcome == "PASSED" else "FAILED")
    return dict(binding=binding, request=result["request"])


async def close(stores):
    identity = await verify(stores())
    await command(stores("owner"), "respond", outcome="RESOLVED", **identity)
    assert (await view(stores(), "validation"))["can_close"]
    return await command(
        stores(), "close", reason="Matched February totals using the revised reporting guide"
    )
