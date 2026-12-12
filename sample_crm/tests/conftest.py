import asyncio
import os
import subprocess
import sys
from uuid import uuid4

import asyncpg
import pytest

from sample_crm.collection_crm.config import Owner


async def maintenance(statement):
    db = await asyncpg.connect(
        host="127.0.0.1",
        port=55433,
        database="postgres",
        user="crm_owner",
        password=Owner().owner_password.get_secret_value(),
        timeout=4,
    )
    try:
        await db.execute(statement)
    finally:
        await db.close()


@pytest.fixture(scope="module")
def crm_database():
    name = "collectcrm_" + uuid4().hex
    settings = {"CRM_HOST": "127.0.0.1", "CRM_PORT": "55433", "CRM_DATABASE": name}

    def execute(*args):
        subprocess.run([sys.executable, "-m", *args], env=os.environ | settings, check=True)

    asyncio.run(maintenance(f'CREATE DATABASE "{name}"'))
    try:
        execute("sample_crm.collection_crm", "migrate")
        execute("alembic", "-c", "sample_crm/alembic.ini", "downgrade", "base")
        execute("sample_crm.collection_crm", "migrate")
        for _ in range(2):
            execute("sample_crm.collection_crm", "seed")
        yield dict(database=name, host="127.0.0.1", port=55433)
    finally:
        asyncio.run(maintenance(f'DROP DATABASE "{name}"'))
