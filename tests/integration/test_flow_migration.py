"""Carry a real released product batch and an engineering investigation through 0005."""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.agent.fixture import finish
from evaluation_fixtures.product.fixture import drive, propose, ready, start, target
from resolveos.agent.models import Action
from resolveos.engineering.models import Attempt, Investigation
from resolveos.product.contracts import Release
from resolveos.product.models import Decision, Dependency, Revision, Ticket
from resolveos.product.tickets import release
from tests.disposable import disposable, migrate


@pytest.fixture
def database():
    # Never downgrade the shared test session.
    with disposable() as url:
        migrate(url, "upgrade", "head")
        yield url


@pytest.mark.integration
async def test_populated_phase_six_upgrade(ctx, database):
    c = await start(ctx, database)
    await ready(c)
    await c.decide()
    await drive(c, propose, finish)
    ids = await release(
        c.store(),
        Release(**target(await c.view()), plan=(await c.view("plans"))["plans"][0]["plan"]),
    )
    async with c.store().transaction("legacy", write=True) as u:
        investigation = await u.insert(
            Investigation(
                **u.keys,
                run_id=c.run,
                repository="legacy",
                baseline="c" * 64,
                profile="collections",
                objective={"sample": True},
            )
        )

        step = await u.db.scalar(select(Action.id).where(Action.run_id == c.run).limit(1))
        await u.insert(
            Attempt(
                **u.keys,
                id=step,
                investigation_id=investigation.id,
                number=1,
                workspace=uuid4(),
                candidate="e" * 64,
                patch="fixture only",
                diff="no code",
                proposal={"legacy": True},
            )
        )

    async def snapshot():
        engine = create_async_engine(database)
        try:
            async with async_sessionmaker(engine)() as db:
                return [
                    list((await db.execute(select(*t.__table__.columns).order_by(t.id))).all())
                    for t in (Ticket, Revision, Dependency, Decision, Investigation, Attempt)
                ]
        finally:
            await engine.dispose()

    before = await snapshot()
    assert list(map(len, before)) == [len(ids), 1, 1, 1, 1, 1]
    for op, rev in (("downgrade", "0005"), ("upgrade", "head")):
        await asyncio.to_thread(migrate, database, op, rev)
        assert await snapshot() == before
    await asyncio.to_thread(migrate, database, "check")
