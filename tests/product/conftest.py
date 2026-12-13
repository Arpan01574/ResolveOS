"""Count scripted reservations and dispatched tools for each unique synthetic organization."""

import pytest
from sqlalchemy import select

from resolveos.agent.models import Run


@pytest.fixture
async def usage(ctx, record_property):
    yield
    async with ctx.db() as session:
        rows = list(
            await session.scalars(select(Run.spend).where(Run.organization_id == ctx.org.id))
        )
        record_property("script_steps", sum(row["calls"] for row in rows))
        record_property("tool_calls", sum(row["tools"] for row in rows))
