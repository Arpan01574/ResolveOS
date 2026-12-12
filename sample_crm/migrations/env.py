import asyncio

from alembic import context
from sqlalchemy import Connection

from sample_crm.collection_crm.config import Owner


def apply(connection: Connection) -> None:
    context.configure(connection=connection, version_table="crm_revision")
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    engine = Owner().engine()
    try:
        async with engine.connect() as conn:
            await conn.run_sync(apply)
    finally:
        await engine.dispose()


asyncio.run(main())
