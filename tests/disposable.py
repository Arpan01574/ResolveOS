"""Always create an isolated database. Never consume a supplied URL."""

import asyncio
import os
import subprocess
import sys
from contextlib import contextmanager
from uuid import uuid4

import asyncpg
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class TestCredentials(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    test_db_password: SecretStr


def endpoint() -> URL:
    password = TestCredentials().test_db_password.get_secret_value()
    if not password:
        raise ValueError("Set TEST_DB_PASSWORD for the local test cluster")
    return URL.create(
        "postgresql+asyncpg",
        username="resolveos_test",
        password=password,
        host="127.0.0.1",
        port=55432,
        database="postgres",
    )


async def maintenance(url, sql):
    connection = await asyncpg.connect(
        user=url.username,
        password=url.password,
        host=url.host,
        port=url.port,
        database=url.database,
        timeout=5,
    )
    try:
        await connection.execute(sql)
    finally:
        await connection.close()


def migrate(url, *args):
    subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        check=True,
        env={**os.environ, "DATABASE_URL": url, "ENVIRONMENT": "testing"},
    )


@contextmanager
def disposable():
    admin = endpoint()
    name = "resolveos_test_" + uuid4().hex
    asyncio.run(maintenance(admin, f'CREATE DATABASE "{name}"'))
    try:
        yield admin.set(database=name).render_as_string(hide_password=False)
    finally:
        asyncio.run(maintenance(admin, f'DROP DATABASE "{name}"'))
