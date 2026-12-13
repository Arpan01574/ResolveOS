"""Deliberately terminate only this test process at deterministic persistence boundaries."""

import asyncio
import os
import sys
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.agent.fixture import Script, ask, runtime
from resolveos.flow.contracts import Settings
from resolveos.flow.queue import claim
from resolveos.flow.worker import Worker
from resolveos.memory.store import Store


def interrupt(_data):
    os._exit(44)


async def main():
    mode, org, actor, issue = sys.argv[1:]
    url = os.environ["DATABASE_URL"]
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    store = Store(sessions, UUID(org), UUID(actor), UUID(issue))
    if mode == "ask":
        agent = runtime(store, url, ask())
        rid = await agent.start()
        assert (await agent.resume(rid))["status"] == "WAITING_FOR_INPUT"
        os._exit(43)
    kind = "RESUME" if mode == "model" else "REMIND"
    cfg = Settings(enabled={kind}, worker="interrupted")
    lease = await claim(sessions, UUID(org), cfg)
    assert lease and lease.issue == UUID(issue)
    if mode == "claim":
        os._exit(41)
    worker = Worker(sessions, UUID(org), url, cfg, provider=Script(interrupt))
    await worker.execute(lease)
    assert mode == "committed"
    os._exit(42)


if __name__ == "__main__":
    asyncio.run(main())
