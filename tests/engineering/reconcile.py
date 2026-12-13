"""Interrupt the disposable publication fixture before any transport can run."""

import asyncio
import os
import sys
from unittest.mock import patch
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from resolveos.engineering.publication import publish
from resolveos.memory.store import Store


async def interrupt(self, ws, target, preview, *, reconcile):
    if reconcile and target["owner"] == "fixture" and target["repository"] == "demo":
        os._exit(73)
    raise AssertionError("Expected fixture reconciliation only")


async def main():
    org, actor, issue, rid = map(UUID, sys.argv[1:])
    engine = create_async_engine(os.environ["DATABASE_URL"], hide_parameters=True)
    try:
        store = Store(async_sessionmaker(engine, expire_on_commit=False), org, actor, issue)
        with patch("resolveos.engineering.github.GitHub.publish", interrupt):
            await publish(store, rid)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
