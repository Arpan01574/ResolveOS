"""ResolveBench uses the same PostgreSQL and API fixtures as the regression suite."""

from collections import Counter

import pytest
from sqlalchemy import select

from resolveos.flow.models import Attempt, Block, Change, Job, Notice
from tests.memory.conftest import stores as stores


@pytest.fixture(autouse=True)
async def measure(ctx, record_property):
    yield
    async with ctx.db() as db:

        async def rows(t):
            return list(await db.scalars(select(t).where(t.organization_id == ctx.org.id)))

        jobs = await rows(Job)
        attempts = await rows(Attempt)
        blocks = await rows(Block)
        notices = await rows(Notice)
        events = await rows(Change)
        record_property(
            "flow",
            dict(
                jobs=len(jobs),
                states=dict(Counter(j.state for j in jobs)),
                attempts=dict(Counter(a.outcome for a in attempts)),
                queue_ms=[a.delay_ms for a in attempts if a.outcome == "CLAIMED"],
                duration_ms=[
                    a.duration_ms
                    for a in attempts
                    if a.outcome in {"SUCCEEDED", "RETRY", "DEAD_LETTER", "PAUSED"}
                ],
                transitions=sum(e.before != e.after for e in events),
                reopened=sum(e.kind == "REOPENED" for e in events),
                closures=sum(e.kind == "CLOSURE" for e in events),
                reminders=sum(n.category == "FOLLOW_UP" for n in notices),
                notices=len(notices),
                duplicate_notices=len(notices)
                - len({(n.issue_id, n.recipient, n.key) for n in notices}),
                duplicate_blocks=sum(b.resolved is None for b in blocks)
                - len({(b.issue_id, b.key) for b in blocks if not b.resolved}),
            ),
        )
