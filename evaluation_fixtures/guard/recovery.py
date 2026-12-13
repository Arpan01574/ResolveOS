"""Operator-invoked synthetic drill on the isolated ros-guard development cluster."""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from evaluation_fixtures.agent.fixture import finish, runtime
from evaluation_fixtures.flow.fixture import enroll, report, verify, worker
from evaluation_fixtures.product.fixture import drive, propose, ready, start, target
from resolveos.core.config import Settings
from resolveos.flow.pulse import observe
from resolveos.main import create_app
from resolveos.ops.backup import SOURCE, Cluster
from resolveos.product.contracts import Release
from resolveos.product.tickets import release
from resolveos.sandbox.workspace import digest as baseline
from resolveos.sandbox.workspace import snapshot
from tests.conftest import config, ctx, digest, password
from tests.engineering.test_workflow import DASH


class Owner(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    postgres_password: SecretStr


async def seed(url):
    pw = password.__wrapped__()
    async with asynccontextmanager(ctx.__wrapped__)(
        url, config.__wrapped__(), digest.__wrapped__(pw), pw
    ) as c:
        product = await start(c, url)
        await ready(product)
        assert (await product.decide()).status_code == 200
        await drive(product, propose, finish)
        await release(
            product.store(),
            Release(
                **target(await product.view()),
                plan=(await product.view("plans"))["plans"][0]["plan"],
            ),
        )
        await enroll(c, product.store("admin"))
        w = worker(c, url)
        async with observe(w):
            assert await w.once()
        delivery = await report(c)
        await enroll(c, delivery)
        await verify(delivery)
        engineering = await report(c)
        os.environ["RESOLVEOS_ENGINEERING_ORG"] = str(c.org.id)
        os.environ["RESOLVEOS_ENGINEERING_BASELINE"] = baseline(snapshot())
        await runtime(engineering, url).start(engineering=DASH)
        return c.users["admin"].email, pw, product.path, f"{c.path}/{delivery.issue_id}"


async def inspect(settings, identity):
    email, pw, product, delivery = identity
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/health/ready")).is_success
        token = await client.post("/api/v1/auth/login", json=dict(email=email, password=pw))
        assert token.is_success
        paths = [
            product,
            product + "/messages",
            product + "/events",
            product + "/product?view=approvals",
            product + "/product?view=tickets",
            delivery + "/flow?view=validation",
            delivery + "/flow?view=jobs",
            product.split("/issues/")[0] + "/notifications",
        ]
        for path in paths:
            r = await client.get(
                path, headers={"Authorization": "Bearer " + token.json()["access_token"]}
            )
            assert r.is_success and r.json(), (path, r.status_code)
        return len(paths)


def inventory(cluster, name):
    # Hash every complete row locally inside PostgreSQL. Never print identities or data.
    return json.loads(
        cluster.sql(
            name,
            """DO $$ DECLARE t record; BEGIN
        CREATE TEMP TABLE inventory(name text, rows bigint, signature text);
        FOR t IN SELECT schemaname,tablename FROM pg_tables WHERE schemaname IN ('public','resolve_graph')
        LOOP
        EXECUTE format('INSERT INTO inventory SELECT %L,count(*),md5(string_agg(h,chr(44) ORDER BY h)) FROM (SELECT md5(to_jsonb(r)::text) h FROM %I.%I r) q', t.tablename,t.schemaname,t.tablename);
        END LOOP; END $$;
        SELECT json_object_agg(name,json_build_array(rows,signature)) FROM inventory""",
        )
    )


def main():
    os.environ["RESOLVEOS_LLM_PROVIDER"] = "disabled"
    os.environ["RESOLVEOS_GITHUB_ENABLED"] = "false"
    cluster = Cluster("ros-guard")
    settings = Settings()
    url = make_url(settings.database_url.get_secret_value())
    assert (url.host, url.port, url.username, url.database) == (
        "127.0.0.1",
        5432,
        "resolveos_app",
        SOURCE,
    )
    assert (
        cluster.sql(SOURCE, "SELECT count(*) FROM users WHERE email NOT LIKE '%@example.org'")
        == "0"
    )
    owner = url.set(
        username="resolveos_owner", password=Owner().postgres_password.get_secret_value()
    )
    identity = asyncio.run(seed(owner.render_as_string(hide_password=False)))
    rows = inventory(cluster, SOURCE)
    counts = {key: value[0] for key, value in rows.items() if value[0]}
    for key in (
        "checkpoints",
        "issue_events",
        "issue_messages",
        "memory_evidence",
        "memory_records",
        "engineering_investigations",
        "engineering_tickets",
        "product_revisions",
        "product_decisions",
        "flow_jobs",
        "flow_notices",
        "worker_pulses",
        "flow_validations",
    ):
        assert counts.get(key), key
    metadata = cluster.backup()
    print(json.dumps(metadata), flush=True)
    with cluster.restore(UUID(metadata["id"])) as result:
        assert rows == inventory(cluster, result["database"])
        settings.database_url = SecretStr(
            url.set(database=result["database"]).render_as_string(hide_password=False)
        )
        reads = asyncio.run(inspect(settings, identity))
        print(
            json.dumps(
                dict(result=result, matched=len(rows), counts=counts, authenticated_reads=reads)
            )
        )


if __name__ == "__main__":
    main()
