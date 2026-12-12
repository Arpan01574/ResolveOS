import asyncio
import json
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.memory.runner import setup
from resolveos.memory.manager import MemoryManager
from resolveos.memory.models import Record
from resolveos.persistence.models import Event, Issue, Message
from tests.disposable import disposable, migrate

pytestmark = pytest.mark.integration


def test_upgrade_with_history():
    async def seed(url):
        engine = create_async_engine(url)
        try:
            s, _ = await setup(async_sessionmaker(engine, expire_on_commit=False))
            async with s.sessions() as db:
                return s, await db.scalar(select(Message.id)), await db.scalar(select(Event.id))
        finally:
            await engine.dispose()

    async def verify(url, expected):
        engine = create_async_engine(url)
        try:
            s, message, event = expected
            async with async_sessionmaker(engine)() as db:
                assert await db.scalar(select(Message.id)) == message
                assert await db.scalar(select(Event.id)) == event
                assert await db.scalar(select(Issue.id)) == s.issue_id
                assert await db.scalar(select(Issue.version)) == 1
                assert await db.scalar(
                    text("SELECT extversion FROM pg_extension WHERE extname='vector'")
                )
        finally:
            await engine.dispose()

    with disposable() as url:
        migrate(url, "upgrade", "0001")
        expected = asyncio.run(seed(url))
        for op, target in [("upgrade", "head"), ("downgrade", "0001"), ("upgrade", "head")]:
            migrate(url, op, target)
            asyncio.run(verify(url, expected))
        s = expected[0]

        def cli(action, *args):
            r = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "resolveos.memory",
                    action,
                    "--org",
                    str(s.organization_id),
                    "--actor",
                    str(s.user_id),
                    "--issue",
                    str(s.issue_id),
                    *args,
                ],
                env={**os.environ, "DATABASE_URL": url},
                text=True,
                capture_output=True,
                check=True,
            )
            return json.loads(r.stdout)

        assert cli("init") == cli("inspect")
        assert cli("ingest", "--name", "operations.md")["approval"] == "approved"
        assert cli("search", "OUTBOUND", "--mode", "lexical")["hits"][0]["heading"] == "OUTBOUND v1"
        assert cli("compact", "reports")["blocks"]


async def test_evidence_fk(ctx, core, stores):
    s = stores()
    other, _ = await setup(ctx.db)
    e = (await MemoryManager(other).core.initialize()).records[0].evidence_id
    with pytest.raises(IntegrityError):
        async with ctx.db.begin() as db:
            db.add(
                Record(
                    id=uuid4(),
                    organization_id=s.organization_id,
                    issue_id=s.issue_id,
                    actor_id=s.user_id,
                    kind="claim",
                    body="invalid",
                    evidence_id=e,
                )
            )
