import asyncio
from uuid import UUID, uuid4

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from resolveos.agent.models import Base
from resolveos.domain.enums import EventType, Role
from resolveos.persistence.models import Event, Issue, Membership, Message, Organization, User
from tests.disposable import disposable, migrate

pytestmark = pytest.mark.integration


async def test_missing_schema(ctx):
    async with ctx.db.begin() as db:
        await db.execute(text("ALTER TABLE issue_events RENAME TO unavailable_events"))
    try:
        assert (await ctx.client.get("/health/live")).status_code == 200
        response = await ctx.client.get("/health/ready")
        assert response.status_code == 503
        assert response.json()["error"] == "not_ready"
    finally:
        async with ctx.db.begin() as db:
            await db.execute(text("ALTER TABLE unavailable_events RENAME TO issue_events"))


def test_migration_cycle():
    async def verify(url, up):
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection:
                names = await connection.run_sync(lambda c: set(inspect(c).get_table_names()))
                assert names - {"alembic_version"} == (set(Base.metadata.tables) if up else set())
                assert await connection.scalar(text("SELECT vector_dims('[1,2]'::vector)")) == 2
                if up:
                    indexes = await connection.run_sync(lambda c: inspect(c).get_indexes("issues"))
                    assert {"ix_issues_feed", "ix_issues_own"} <= {idx["name"] for idx in indexes}
                    assert (
                        await connection.scalar(text("SELECT version_num FROM alembic_version"))
                        == "0007"
                    )
        finally:
            await engine.dispose()

    with disposable() as url:
        for up in (True, False, True):
            migrate(url, *("upgrade", "head") if up else ("downgrade", "base"))
            asyncio.run(verify(url, up))
        migrate(url, "check")


async def test_constraints(ctx, issue, digest):
    uid = ctx.users["owner"].id
    org = ctx.org.id
    iid = UUID(issue.split("/")[-1])
    other = ctx.other.id
    outsider = ctx.users["outside"].id
    for row in [
        User(email=ctx.users["owner"].email, password_hash=digest, full_name="copy"),
        Organization(slug=ctx.org.slug, name="copy"),
        Membership(organization_id=org, user_id=uid, role=Role.ADMIN),
        Membership(organization_id=org, user_id=uuid4(), role=Role.ADMIN),
        Membership(organization_id=other, user_id=uid, role="ROOT"),
        Issue(organization_id=other, reported_by=uid),
        Message(
            issue_id=iid,
            organization_id=other,
            actor_user_id=outsider,
            content="cross",
            sequence_number=2,
        ),
        Message(
            issue_id=iid,
            organization_id=org,
            actor_user_id=outsider,
            content="cross",
            sequence_number=2,
        ),
        Event(
            issue_id=iid,
            organization_id=other,
            actor_user_id=outsider,
            event_type=EventType.MESSAGE,
            request_id=uuid4(),
            sequence_number=2,
        ),
        Event(
            issue_id=iid,
            organization_id=org,
            actor_user_id=uid,
            event_type=EventType.MESSAGE,
            request_id=uuid4(),
            sequence_number=1,
        ),
    ]:
        with pytest.raises(IntegrityError):
            async with ctx.db.begin() as db:
                db.add(row)


@pytest.mark.parametrize(
    "table,reply", [("issue_messages", False), ("issue_events", False), ("issue_events", True)]
)
async def test_rollback(ctx, issue, table, reply):
    # Fail a real insert after earlier statements in the transaction succeeded.
    async with ctx.db.begin() as db:
        await db.execute(
            text(f"ALTER TABLE {table} ADD CONSTRAINT inject_failure CHECK (false) NOT VALID")
        )
    try:
        response = await ctx.client.post(
            issue + "/messages" if reply else ctx.path,
            headers=ctx.auth(),
            json={"content": "secret business data"}
            if reply
            else {"problem_statement": "secret business data"},
        )
        assert response.status_code == 409
        assert response.json() == {
            "error": "conflict",
            "request_id": response.headers["x-request-id"],
        }
    finally:
        async with ctx.db.begin() as db:
            await db.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT inject_failure"))
    async with ctx.db() as db:
        for name in ("issues", "issue_messages", "issue_events"):
            count = await db.scalar(
                text(f"SELECT count(*) FROM {name} WHERE organization_id=:org"), {"org": ctx.org.id}
            )
            assert count == 1
        assert (
            await db.scalar(
                text("SELECT version FROM issues WHERE organization_id=:org"), {"org": ctx.org.id}
            )
            == 1
        )
