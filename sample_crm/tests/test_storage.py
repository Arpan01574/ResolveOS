import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from sample_crm.collection_crm.config import Diagnostic, Owner, Runtime

pytestmark = pytest.mark.integration


async def test_diagnostic_is_foreign_to_resolveos(crm_database):
    import asyncpg

    from tests.disposable import endpoint

    target = endpoint()
    # Only the fixed disposable Phase 1 cluster is contacted.
    db = await asyncpg.connect(
        user=target.username,
        password=target.password,
        database="postgres",
        host="127.0.0.1",
        port=55432,
        timeout=4,
    )
    try:
        assert not await db.fetchval(
            "SELECT EXISTS(SELECT FROM pg_roles WHERE rolname IN ('crm_api','crm_diagnostic'))"
        )
    finally:
        await db.close()


async def test_seed_and_rollback(crm_database):
    engine = Owner(**crm_database).engine()
    try:
        async with engine.connect() as db:
            for table, count in dict(
                agents=12, customers=240, payments=1509, calls=600, activities=1500, policies=1
            ).items():
                assert await db.scalar(text(f"SELECT count(*) FROM {table}")) == count
            assert await db.scalar(text("SELECT version_num FROM crm_revision")) == "crm_001"
            assert await db.scalar(text("SELECT to_regclass('issues') IS NULL"))
        for invalid in [
            "amount_minor=-1",
            "status='OTHER'",
            "customer_id=gen_random_uuid()",
            "transaction_reference='duplicate'",
        ]:
            with pytest.raises(IntegrityError):
                async with engine.begin() as db:
                    await db.execute(text("UPDATE policies SET approved=false"))
                    await db.execute(text("UPDATE payments SET " + invalid))
        async with engine.connect() as db:
            assert await db.scalar(text("SELECT approved FROM policies"))
    finally:
        await engine.dispose()


@pytest.mark.parametrize("config", [Diagnostic, Runtime])
async def test_roles(crm_database, config):
    engine = config(**crm_database).engine()
    try:
        async with engine.connect() as db:
            assert await db.scalar(text("SELECT count(*) FROM payments")) == 1509
            assert not await db.scalar(
                text("SELECT EXISTS(SELECT FROM pg_database WHERE datname='resolveos')")
            )
        for query in [
            "INSERT INTO payments SELECT * FROM payments LIMIT 0",
            "UPDATE payments SET amount_minor=1",
            "DELETE FROM customers",
            "UPDATE policies SET approved=false",
            "ALTER TABLE agents ADD COLUMN x integer",
            "CREATE TABLE extra(i int)",
        ]:
            with pytest.raises(DBAPIError) as error:
                async with engine.begin() as db:
                    # PostgreSQL grants must still deny writes if the session default is changed.
                    await db.execute(text("SET TRANSACTION READ WRITE"))
                    await db.execute(text(query))
            assert error.value.orig.sqlstate == "42501"
    finally:
        await engine.dispose()
