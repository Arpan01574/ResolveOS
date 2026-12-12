from datetime import datetime
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from sample_crm.collection_crm import dialer
from sample_crm.collection_crm.config import Diagnostic, Runtime
from sample_crm.collection_crm.main import create_app
from sample_crm.collection_crm.seed import key

pytestmark = pytest.mark.integration


async def test_tcp_diagnostics(crm_database, monkeypatch):
    import asyncio
    import socket

    import uvicorn

    from sample_crm import diagnose
    from sample_crm.collection_crm.analytics import Window

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        monkeypatch.setattr(diagnose, "BASE", f"http://127.0.0.1:{sock.getsockname()[1]}/api/v1/")
        server = uvicorn.Server(
            uvicorn.Config(create_app(Runtime(**crm_database)), access_log=False, log_config=None)
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                    await asyncio.sleep(0.01)
                period = dict(start="2026-02-02", end="2026-02-03")
                report = await diagnose.request("dashboard", period)
                history = await diagnose.request("logs", dict(request_id=report["request_id"]))
                assert (
                    history["data"][0]["amount_minor"] == report["data"]["amount_minor"] == 15000000
                )
                actual = await diagnose.audit(
                    Diagnostic(**crm_database), Window.model_validate(period)
                )
                assert {r["status"]: r["total_minor"] for r in actual} == {
                    "SETTLED": 12000000,
                    "FAILED": 3000000,
                }
        finally:
            server.should_exit = True
            await task


async def test_observed_baseline(api):
    import json

    from evaluation_fixtures.crm.evaluate import require_evidence
    from evaluation_fixtures.crm.verifier import day, verify

    observations = {}
    results = await verify(api, "candidate_verification", observations=observations)
    require_evidence(
        ["failed", "pending", "refunded", "midnight"], "reports=" + json.dumps(observations)
    )
    print("Baseline", results)
    assert {k for k, v in results.items() if not v} == {"failed", "pending", "refunded", "midnight"}
    for n, total in [(2, 15000000), (4, 30000), (5, 16000), (8, 41000)]:
        response = await api.get("dashboard/collections" + day(n))
        rid = response.headers["x-request-id"]
        print(rid, response.status_code, response.json())
        assert response.json()["amount_minor"] == total
        (logged,) = (await api.get("diagnostics/logs?request_id=" + rid)).json()
        assert logged["amount_minor"] == total
    for hour, reason in [("18:59", "ALLOW"), ("19:00", "OUTSIDE_HOURS")]:
        response = await api.post(
            "dialer/eligibility", json={"at": "2026-02-02T" + hour + ":00+05:30"}
        )
        (logged,) = (
            await api.get("diagnostics/logs?request_id=" + response.headers["x-request-id"])
        ).json()
        assert logged["decision"] == reason
    agent = str(key("agent", 0))
    by_agent = (await api.get("productivity/agents/" + agent)).json()
    assert by_agent == (await api.get("productivity/summary?agent_id=" + agent)).json()
    assert by_agent["attempted"] > 0


@pytest.fixture
async def api(crm_database):
    cfg = Runtime(**crm_database)
    app = create_app(cfg)
    app.dependency_overrides[dialer.clock] = lambda: datetime.fromisoformat(
        "2026-02-02T13:30:00+00:00"
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://crm/api/v1/",
            headers={"X-CRM-Key": cfg.api_key.get_secret_value()},
        ) as client,
    ):
        yield client


async def test_catalog(api):
    assert (await api.get("agents", headers={"X-CRM-Key": "wrong"})).status_code == 401
    for name in ("agents", "customers", "payments", "policies"):
        page = (await api.get(name + "?limit=1")).json()
        assert len(page) == 1
        assert (await api.get(name + "/" + page[0]["id"])).json() == page[0]
        assert (await api.get(name + "/" + str(uuid4()))).status_code == 404
    assert (await api.get("agents?offset=1&limit=1")).json() != (
        await api.get("agents?limit=1")
    ).json()
    for path in [
        "agents?limit=999",
        "payments?status=BAD",
        "dashboard/collections?start=2027-01-01",
        "payments?agent_id=invalid",
    ]:
        assert (await api.get(path)).status_code == 422


async def test_dialer(api, crm_database):
    response = await api.post(
        "dialer/calls",
        json=dict(customer_id=str(key("customer", 0)), agent_id=str(key("agent", 0))),
    )
    assert response.status_code == 201
    assert response.json()["reason"] == "OUTSIDE_HOURS"
    engine = Diagnostic(**crm_database).engine()
    try:
        async with engine.connect() as db:
            assert (
                await db.scalar(
                    text("SELECT status FROM calls WHERE id=:id"),
                    {"id": response.json()["call_id"]},
                )
                == "DENIED"
            )
    finally:
        await engine.dispose()
    assert (
        await api.post("dialer/eligibility", json={"at": "2026-01-01T13:30:00"})
    ).status_code == 422


async def test_unavailable(crm_database):
    app = create_app(Runtime(**(crm_database | dict(port=1))))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://crm") as client,
    ):
        assert (await client.get("/health/live")).status_code == 200
        r = await client.get("/health/ready")
        assert r.status_code == 503 and "127.0.0.1" not in r.text
