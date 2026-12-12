"""Exercise both deployment grant branches on disposable PostgreSQL."""

import asyncio
from uuid import UUID

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.agent.fixture import ask, call, runtime
from evaluation_fixtures.memory.runner import setup
from resolveos.agent.contracts import Answer
from resolveos.memory.contracts import Proposal
from resolveos.memory.manager import MemoryManager
from resolveos.memory.sources import Query
from tests.disposable import disposable


def apply_foundation(connection):
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    with Operations.context(MigrationContext.configure(connection)):
        for revision in ("0001", "0002", "0003", "0004", "0005", "0006", "0007"):
            script.get_revision(revision).module.upgrade()


async def verify_runtime(url):
    engine = create_async_engine(url)
    try:
        async with engine.connect() as db:
            # This transaction rolls back temporary roles, schema and grants even on failure.
            await db.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            for role in ("resolveos_owner", "resolveos_app"):
                if not await db.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname=:name"), {"name": role}
                ):
                    await db.execute(text(f"CREATE ROLE {role} NOLOGIN"))
            await db.execute(text("GRANT CREATE, USAGE ON SCHEMA public TO resolveos_owner"))
            # The migration owner creates the isolated checkpoint schema.
            await db.execute(
                text(
                    """DO $$ BEGIN EXECUTE format('GRANT CREATE ON DATABASE %I TO resolveos_owner',current_database()); END $$"""
                )
            )
            await db.execute(text("GRANT USAGE ON SCHEMA public TO resolveos_app"))
            await db.execute(text("SET LOCAL ROLE resolveos_owner"))
            await db.run_sync(apply_foundation)
            await db.execute(text("SET LOCAL ROLE resolveos_app"))
            for table in (
                "engineering_investigations",
                "engineering_attempts",
                "engineering_verifications",
                "engineering_publications",
                "product_investigations",
                "product_mandates",
                "product_revisions",
                "product_reviews",
                "product_resolutions",
                "product_decisions",
                "product_plans",
                "engineering_tickets",
                "engineering_ticket_dependencies",
            ):
                assert await db.scalar(
                    text(
                        f"SELECT has_table_privilege('{table}', 'INSERT') AND has_table_privilege('{table}', 'SELECT') AND NOT has_table_privilege('{table}', 'DELETE') AND NOT has_column_privilege('{table}', 'id', 'UPDATE')"
                    )
                )
            assert await db.scalar(
                text(
                    "SELECT has_column_privilege('engineering_publications', 'outcome', 'UPDATE') AND NOT has_column_privilege('engineering_publications','binding','UPDATE')"
                )
            )
            assert await db.scalar(text("SELECT current_user")) == "resolveos_app"
            for table in (
                "organizations",
                "users",
                "memberships",
                "issues",
                "issue_messages",
                "issue_events",
            ):
                assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == 0
            for table in ("issues", "issue_messages", "issue_events"):
                await db.execute(text(f"INSERT INTO {table} SELECT * FROM {table} WHERE false"))
            await db.execute(text("UPDATE issues SET version=version+1, updated_at=now()"))
            for table in (
                "memory_records",
                "memory_evidence",
                "memory_conflicts",
                "memory_revisions",
                "knowledge_revisions",
                "knowledge_chunks",
                "memory_vectors",
            ):
                await db.execute(text(f"INSERT INTO {table} SELECT * FROM {table} WHERE false"))
            await db.execute(text("UPDATE memory_records SET pin=NULL"))
            await db.execute(text("UPDATE memory_vectors SET vector=NULL"))
            await db.execute(text("UPDATE memory_conflicts SET resolution=NULL"))
            await db.execute(text("SELECT thread_id FROM resolve_graph.checkpoints LIMIT 1"))
            for statement in (
                "CREATE TABLE resolve_graph.denied(id int)",
                "CREATE SCHEMA unauthorized",
                "DROP TABLE flow_responses",
                "UPDATE product_plans SET id=id",
                "DELETE FROM engineering_verifications",
                "CREATE TABLE public.denied(id int)",
                "UPDATE flow_validations SET outcome=outcome",
                "DELETE FROM resolve_graph.checkpoints",
                "DELETE FROM agent_events",
                "UPDATE flow_events SET reason=reason",
                "UPDATE flow_jobs SET kind=kind",
                "DELETE FROM flow_notices",
                "DELETE FROM worker_pulses",
                "UPDATE worker_pulses SET profile=profile",
                "DELETE FROM flow_responses",
                "UPDATE engineering_verifications SET status=status",
                "UPDATE engineering_attempts SET workspace=workspace",
                "UPDATE product_reviews SET id=id",
                "UPDATE flow_deliveries SET artifact=artifact",
                "UPDATE product_revisions SET number=2",
                "DELETE FROM product_reviews",
                "UPDATE product_decisions SET choice=\u0027APPROVE\u0027",
                "DELETE FROM engineering_tickets",
                "UPDATE memory_evidence SET body='changed'",
                "UPDATE knowledge_revisions SET approval='approved'",
                "UPDATE memory_records SET body='changed'",
                "DELETE FROM memory_revisions",
                "DELETE FROM knowledge_chunks",
                "UPDATE issues SET status='NEW'",
                "UPDATE users SET is_active=false",
                "UPDATE memberships SET role='ADMIN'",
                "INSERT INTO organizations SELECT * FROM organizations",
                "DELETE FROM issue_events",
                "UPDATE issue_events SET sequence_number=1",
                "DELETE FROM issue_messages",
                "CREATE TABLE forbidden(id int)",
            ):
                with pytest.raises(DBAPIError) as denied:
                    async with db.begin_nested():
                        await db.execute(text(statement))
                assert denied.value.orig.sqlstate == "42501"
            await db.execute(text("SET LOCAL ROLE resolveos_owner"))
            store, _ = await setup(
                async_sessionmaker(
                    db, expire_on_commit=False, join_transaction_mode="create_savepoint"
                )
            )
            await db.execute(text("SET LOCAL ROLE resolveos_app"))
            from resolveos.flow.contracts import Enroll, Transition
            from resolveos.flow.service import execute

            await execute(store, Enroll(action="enroll", owner=store.user_id, reason="Role check"))
            assert (await execute(store, Transition(action="investigate", reason="Role check")))[
                "status"
            ] == "INVESTIGATING"
            m = MemoryManager(store)
            assert (await m.core.initialize()).version == 1
            fact = await m.core.propose(Proposal(kind="fact", body="Report received"))
            await m.core.pin(fact.id, "review")
            await m.archive.load_crm("operations.md")
            assert (await m.search(Query(query="OUTBOUND", mode="lexical", policy=True))).hits
            rt = runtime(store, url, call("note", body="candidate"), ask())
            rid = await rt.start()
            for step in (1, 2):
                await rt.decide(rid, step)
                await rt.execute(rid, step)
            pending = (await rt.inspect(rid))["pending"]
            await rt.respond(rid, UUID(pending["id"]), Answer(response="February"))
            await rt.cancel(rid)
            assert (await rt.inspect(rid))["status"] == "CANCELLED"
            from resolveos.product.contracts import Assignment
            from resolveos.product.revisions import appoint
            from resolveos.product.views import View, inspect

            rt = runtime(
                store,
                url,
                call(
                    "product_edit",
                    expected=0,
                    reason="Restricted role draft",
                    sections={"questions": ["Who sets targets?"]},
                ),
            )
            rid = await rt.start(product=True)
            await appoint(store, Assignment(reviewer=store.user_id))
            await rt.decide(rid, 1)
            await rt.execute(rid, 1)
            assert (await inspect(store, View()))["number"] == 1
            await rt.cancel(rid)
            await db.execute(
                text("""INSERT INTO resolve_graph.checkpoints(thread_id, checkpoint_id, checkpoint)
                VALUES ('test', '1', '{}') ON CONFLICT (thread_id,checkpoint_ns,checkpoint_id)
                DO UPDATE SET checkpoint=EXCLUDED.checkpoint,metadata=EXCLUDED.metadata""")
            )
            assert await db.scalar(text("SELECT current_user")) == "resolveos_app"
    finally:
        await engine.dispose()


@pytest.mark.integration
def test_runtime_grants():
    with disposable() as url:
        asyncio.run(verify_runtime(url))


@pytest.mark.integration
def test_postgres_saver_as_application_role():
    """Real saver writes under the migration grants, inside a rolled back transaction."""
    from langgraph.checkpoint.postgres import PostgresSaver
    from langgraph.graph import END, START, StateGraph
    from langsmith import tracing_context
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    from resolveos.agent.runtime import Cursor

    with disposable() as url:
        engine = create_engine(
            make_url(url).set(drivername="postgresql+psycopg"), hide_parameters=True
        )
        try:
            with engine.connect() as db, tracing_context(enabled=False):
                db.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
                for role in ("resolveos_owner", "resolveos_app"):
                    if not db.scalar(
                        text("SELECT 1 FROM pg_roles WHERE rolname=:role"), {"role": role}
                    ):
                        db.execute(text(f"CREATE ROLE {role} NOLOGIN"))
                db.execute(text("GRANT CREATE, USAGE ON SCHEMA public TO resolveos_owner"))
                db.execute(
                    text(
                        """DO $$ BEGIN EXECUTE format('GRANT CREATE ON DATABASE %I TO resolveos_owner',current_database()); END $$"""
                    )
                )
                db.execute(text("SET LOCAL ROLE resolveos_owner"))
                apply_foundation(db)
                db.execute(text("SET LOCAL ROLE resolveos_app"))
                db.execute(text("SET LOCAL search_path=resolve_graph"))
                assert db.scalar(text("SELECT current_user")) == "resolveos_app"
                graph = StateGraph(Cursor)
                graph.add_node("step_forward", lambda state: {"step": state["step"] + 1})
                graph.add_edge(START, "step_forward")
                graph.add_edge("step_forward", END)
                config = {"configurable": {"thread_id": "role-test"}}
                connection = db.connection.driver_connection
                app = graph.compile(checkpointer=PostgresSaver(connection))
                app.invoke(Cursor(step=1, route="next", pending=""), config, durability="sync")
                restored = graph.compile(checkpointer=PostgresSaver(connection))
                assert restored.get_state(config).values["step"] == 2
                assert db.scalar(text("SELECT count(*) FROM checkpoint_writes")) > 0
        finally:
            engine.dispose()
