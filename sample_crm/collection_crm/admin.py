"""Trusted installation operations, excluded from investigation exports."""

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from .config import Provision


async def roles(settings: Provision) -> None:
    engine = settings.engine()
    try:
        async with engine.begin() as db:
            for role, pw in (
                ("crm_api", settings.api_password),
                ("crm_diagnostic", settings.diagnostic_password),
            ):
                if not await db.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname=:name"), {"name": role}
                ):
                    # Quote using PostgreSQL's literal rules. No credentials in command arguments.
                    sql = await db.scalar(
                        text(
                            "SELECT format('CREATE ROLE %I LOGIN PASSWORD %L',CAST(:name AS text),CAST(:pw AS text))"
                        ),
                        {"name": role, "pw": pw.get_secret_value()},
                    )
                    await db.exec_driver_sql(str(sql))
            await db.exec_driver_sql(f'REVOKE ALL ON DATABASE "{settings.database}" FROM PUBLIC')
            await db.exec_driver_sql(
                f'GRANT CONNECT ON DATABASE "{settings.database}" TO crm_api,crm_diagnostic'
            )
            await db.exec_driver_sql(
                "ALTER ROLE crm_diagnostic SET default_transaction_read_only = on"
            )
    finally:
        await engine.dispose()


def migrate() -> None:
    asyncio.run(roles(Provision()))
    command.upgrade(Config(str(Path(__file__).parents[1] / "alembic.ini")), "head")
