"""A separate Python process for each half of an interrupt."""

import asyncio
import os
import sys
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.agent.fixture import ask, call, finish, runtime
from evaluation_fixtures.memory.runner import setup
from resolveos.agent.contracts import Answer
from resolveos.memory.store import Store


async def main():
    url = os.environ["DATABASE_URL"]
    engine = create_async_engine(url, hide_parameters=True)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        if len(sys.argv) == 1:
            store, _ = await setup(factory)
            rt = runtime(store, url, ask())
            rid = await rt.start()
            state = await rt.resume(rid)
            print(store.organization_id, store.user_id, store.issue_id, rid, state["pending"]["id"])
        else:
            org, actor, issue, rid, iid = map(UUID, sys.argv[1:])
            rt = runtime(Store(factory, org, actor, issue), url, call("questions"), finish)
            await rt.respond(rid, iid, Answer(response="January"))
            state = await rt.resume(rid)
            assert state["spend"]["calls"] == 3
            print(state["status"])
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
