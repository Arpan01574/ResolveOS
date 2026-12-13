"""A legacy engineering record must survive both directions on a disposable database."""

import asyncio

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.agent.fixture import runtime
from evaluation_fixtures.memory.runner import setup
from resolveos.engineering.models import Investigation
from tests.disposable import disposable, migrate


@pytest.mark.integration
def test_legacy_engineering():
    async def check(url, ref=None):
        engine = create_async_engine(url)
        try:
            factory = async_sessionmaker(engine, expire_on_commit=False)
            if not ref:
                store, _ = await setup(factory)
                rt = runtime(store, url)
                rid = await rt.start()
                async with store.transaction("legacy", write=True) as u:
                    item = await u.insert(
                        Investigation(
                            **u.keys,
                            run_id=rid,
                            repository="legacy",
                            baseline="c" * 64,
                            profile="collections",
                            objective={"sample": True},
                        )
                    )
                    return item.id
            async with factory() as db:
                assert (
                    await db.scalar(select(Investigation.repository).where(Investigation.id == ref))
                    == "legacy"
                )
        finally:
            await engine.dispose()

    with disposable() as url:
        migrate(url, "upgrade", "0004")
        ref = asyncio.run(check(url))
        for op, rev in (("upgrade", "0005"), ("downgrade", "0004"), ("upgrade", "head")):
            migrate(url, op, rev)
            asyncio.run(check(url, ref))
        migrate(url, "check")
