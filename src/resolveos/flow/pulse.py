"""Worker session liveness is independent of the job lease."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import uuid4

from sqlalchemy.dialects.postgresql import insert

from resolveos.ops.generation import identity as runtime_identity

from .models import Pulse
from .queue import clock
from .worker import Worker


@asynccontextmanager
async def observe(worker: Worker) -> AsyncIterator[None]:
    identity = uuid4()
    period = min(10.0, worker.cfg.heartbeat)
    profile = ",".join(sorted(worker.cfg.enabled)) + "@" + runtime_identity()["policy"]

    async def publish(running: bool) -> None:
        async with worker.sessions.begin() as db:
            now = await clock(db)
            values = dict(
                beat=now,
                deadline=now + timedelta(seconds=max(2.0, 3 * period)),
                active=worker.active,
                running=running,
                failures=worker.failures,
            )
            stmt = insert(Pulse).values(
                id=identity, organization_id=worker.org, profile=profile, **values
            )
            await db.execute(stmt.on_conflict_do_update(index_elements=[Pulse.id], set_=values))

    async def update() -> None:
        while True:
            await asyncio.sleep(period)
            await publish(True)

    await publish(True)
    try:
        async with asyncio.TaskGroup() as group:
            heartbeat = group.create_task(update())
            try:
                yield
            finally:
                heartbeat.cancel()
    finally:
        await publish(False)
