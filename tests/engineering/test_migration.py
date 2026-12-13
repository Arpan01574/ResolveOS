"""Check a populated deployment, including supported downgrade before enrollment."""

import asyncio

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.memory.runner import setup
from resolveos.persistence.models import Issue
from tests.disposable import disposable, migrate

pytestmark = pytest.mark.integration


def test_populated_upgrade():
    async def verify(url, ref=None):
        engine = create_async_engine(url)
        try:
            factory = async_sessionmaker(engine, expire_on_commit=False)
            if not ref:
                store, _ = await setup(factory)
                return store.issue_id
            async with factory() as db:
                assert await db.scalar(select(Issue.id).where(Issue.id == ref)) == ref
                assert (await db.scalar(text("SELECT version_num FROM alembic_version"))) in {
                    "0003",
                    "0007",
                }
        finally:
            await engine.dispose()

    with disposable() as url:
        migrate(url, "upgrade", "0003")
        ref = asyncio.run(verify(url))
        for op, rev in [("upgrade", "head"), ("downgrade", "0003"), ("upgrade", "head")]:
            migrate(url, op, rev)
            asyncio.run(verify(url, ref))
        migrate(url, "check")
