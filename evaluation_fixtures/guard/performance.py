"""Bounded ASGI and PostgreSQL workload. No provider, repository or remote traffic."""

import asyncio
import json
import logging
import math
from contextlib import AsyncExitStack, asynccontextmanager
from statistics import median
from time import perf_counter, process_time

from sqlalchemy import event, text

from evaluation_fixtures.flow.fixture import enroll, worker
from evaluation_fixtures.product.fixture import ready
from evaluation_fixtures.product.fixture import start as product_start
from resolveos.memory.manager import MemoryManager
from resolveos.memory.sources import Query
from tests.conftest import config, ctx, digest, password
from tests.disposable import disposable, migrate


def stats(values):
    values = sorted(values)
    return dict(
        n=len(values),
        median_ms=round(median(values), 2),
        p95_ms=round(values[math.ceil(len(values) * 0.95) - 1], 2),
    )


async def contention(c, url):
    from uuid import uuid4

    from evaluation_fixtures.agent.fixture import runtime
    from evaluation_fixtures.flow.fixture import report
    from resolveos.agent.planner import build
    from resolveos.agent.service import bound, get_run

    store = await report(c, "Which dashboard receipts were included?")
    rt = runtime(store, url)
    rid = await rt.start()
    path = f"{c.path}/{store.issue_id}/messages"

    async def send():
        start = perf_counter()
        r = await c.client.post(
            path, headers=c.auth(), json={"content": "Update for the current reporting window"}
        )
        assert r.status_code == 201
        return 1000 * (perf_counter() - start)

    solo = []
    competing = []
    locked = []
    for _ in range(6):
        solo.append(await send())
        async with store.transaction("measure_context", write=True) as u:
            start = perf_counter()
            waiting = asyncio.create_task(send())
            run = await get_run(u, rid)
            await build(await bound(u, run, u.org), run, [], rt.config, uuid4())
        locked.append(1000 * (perf_counter() - start))
        competing.append(await waiting)
    print(
        "message_ms",
        dict(
            cold_lock=round(locked[0], 2),
            solo=stats(solo[1:]),
            locked=stats(locked[1:]),
            competing=stats(competing[1:]),
        ),
    )


async def run(url):
    pw = password.__wrapped__()
    hashed = digest.__wrapped__(pw)
    async with AsyncExitStack() as stack:
        # One shared pool and app, ten distinct staff principals and independent issues.
        c = await stack.enter_async_context(
            asynccontextmanager(ctx.__wrapped__)(url, config.__wrapped__(), hashed, pw)
        )
        logging.getLogger("resolveos.requests").setLevel(logging.ERROR)
        logging.getLogger("resolveos.memory").setLevel(logging.ERROR)
        from resolveos.domain.enums import Role
        from resolveos.persistence.models import Membership, User

        async with c.db.begin() as db:
            for i in range(10):
                user = User(email=f"staff{i}@example.org", full_name="staff", password_hash=hashed)
                db.add(user)
                await db.flush()
                db.add(Membership(organization_id=c.org.id, user_id=user.id, role=Role.ADMIN))
                c.users[str(i)] = user
        pool = c.db.kw["bind"].sync_engine
        peak = sql = 0

        @event.listens_for(pool, "before_cursor_execute")
        def count(*_):
            nonlocal sql, peak
            sql += 1
            peak = max(peak, pool.pool.checkedout())

        for n in (1, 5, 10):
            cases = [await product_start(c, url) for _ in range(n)]
            await ready(cases[0])
            stores = [case.store("admin") for case in cases]
            for store in stores:
                await enroll(c, store)
            headers = [c.auth(str(i)) for i in range(n)]
            root = c.path.removesuffix("/issues")

            async def measure(name, fn, repeats=4, n=n):
                nonlocal peak, sql
                sql = peak = 0
                elapsed = []
                bad = 0

                async def one(i):
                    nonlocal bad
                    start = perf_counter()
                    result = await fn(i)
                    elapsed.append(1000 * (perf_counter() - start))
                    if (
                        hasattr(result, "status_code")
                        and result.status_code != 200
                        or result is False
                    ):
                        bad += 1

                start = perf_counter()
                cpu = process_time()
                for _ in range(repeats):
                    await asyncio.gather(*(one(i) for i in range(n)))
                seconds = perf_counter() - start
                print(
                    json.dumps(
                        dict(
                            users=n,
                            operation=name,
                            **stats(elapsed),
                            per_second=round(len(elapsed) / seconds, 2),
                            errors=bad,
                            statements=sql,
                            connections=peak,
                            cpu_ms=round(1000 * (process_time() - cpu)),
                        )
                    )
                )
                assert bad == 0

            for name, path in (
                ("ready", "/health/ready"),
                ("inbox", root + "/notifications"),
                ("issue", c.path + "/{}"),
                ("product", c.path + "/{}/product"),
                ("flow", c.path + "/{}/flow"),
            ):
                await measure(
                    name,
                    lambda i, path=path, stores=stores, headers=headers: c.client.get(
                        path.format(stores[i].issue_id), headers=headers[i]
                    ),
                )
            await measure(
                "lexical",
                lambda i, stores=stores: MemoryManager(stores[i]).search(
                    Query(query="totals", mode="lexical")
                ),
            )
            await measure("track", lambda i: worker(c, url).once(), 1)
        async with c.db() as db:
            print(
                "queue ms",
                (
                    await db.execute(
                        text(
                            "SELECT count(*),round(avg(delay_ms)), max(delay_ms) FROM flow_attempts WHERE outcome='CLAIMED'"
                        )
                    )
                ).one(),
            )
            for row in await db.scalars(
                text(
                    "EXPLAIN SELECT id FROM flow_jobs WHERE organization_id=:org AND state='PENDING' AND due<=now() ORDER BY priority DESC, due LIMIT 1"
                ),
                {"org": c.org.id},
            ):
                print(row)
        await contention(c, url)


if __name__ == "__main__":
    with disposable() as database:
        migrate(database, "upgrade", "head")
        asyncio.run(run(database))
