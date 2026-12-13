"""Single-event-loop admission and per-tenant transaction-scoped capacity."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .errors import Failure


class Gate:
    def __init__(self, capacity: int):
        self.available = capacity

    @contextmanager
    def enter(self) -> Iterator[None]:
        if self.available <= 0:
            raise Failure(429, "capacity_reached")
        self.available -= 1
        try:
            yield
        finally:
            self.available += 1


async def admit(
    db: AsyncSession, org: UUID, category: str, count: Select[tuple[int]], limit: int
) -> None:
    # Identical lock order for a run that also enqueues tracking. No network IO here.
    await db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(str(org), 88))))
    if (await db.scalar(count) or 0) >= limit:
        raise Failure(429, category + "_capacity")
