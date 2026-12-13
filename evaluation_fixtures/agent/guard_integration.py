"""Explicit post-validation pytest target. Requires real model files. No network requests."""

import asyncio
from time import time
from uuid import uuid4

import pytest
from pydantic import SecretStr

from evaluation_fixtures.agent.local_guard import ATTACK, BENIGN, TEXT
from resolveos.agent.dispatch import Session
from resolveos.agent.orchestration import MultiModel
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.routing import GUARD, Resolution, Task
from resolveos.agent.screening import Screen
from resolveos.core.errors import Failure
from tests.agent.test_closure import repair_options
from tests.agent.test_orchestration import config, request


async def test_real_local_capacity_and_screening(tmp_path):
    opts = repair_options(
        tmp_path,
        guard_backend="local",
        assessments=16,
        allocations={Task.SAFETY: 16, Task.VERIFY: 2},
    )
    ledger = Ledger(opts)
    with ledger.transaction() as db:
        db.execute(
            "INSERT INTO state(model,remaining_requests,reset_requests) VALUES(?,?,?)",
            (GUARD, 0, time() + 3600),
        )
    with pytest.raises(Blocked, match="provider_limit"):
        Ledger(opts.model_copy(update={"guard_backend": "hosted"})).preflight(readonly=True)
    assert ledger.preflight(readonly=True) == dict(requests=27, reserved_tokens=120000)
    org = uuid4()
    run = Resolution(id=uuid4(), visibility="staff")
    screen = Screen(org)

    def session():
        return Session(SecretStr("unused"), opts, run, uuid4(), organization=org)

    a, b = session(), session()
    await asyncio.gather(
        screen.inspect(a, "message", BENIGN["request"]),
        screen.inspect(b, "policy", BENIGN["policy"]),
    )
    await screen.inspect(a, "message", BENIGN["request"])
    assert a.checks["screen_hits"] == 1
    await screen.inspect(a, "message", BENIGN["request"], context="different")
    await Screen(uuid4()).inspect(a, "message", BENIGN["request"])
    assert a.checks["screen_misses"] == 3
    assert len(a.checks["local_screening"]["sources"]) == 4
    assert not a.events and not b.events
    for _ in range(2):
        rejected = session()
        with pytest.raises(Failure, match="suspicious_content"):
            await screen.inspect(rejected, "observation", TEXT * 130 + ATTACK)
        assert rejected.checks["guard"] == "quarantined"
        assert not rejected.checks.get("screen_hits")
    with ledger.snapshot() as db:
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0
        assert (
            db.execute("SELECT count(*) FROM local_screens WHERE outcome='malicious'").fetchone()[0]
            == 2
        )
        assert ledger.allowance(db)["requests_left"] == 80


async def test_classifier_precedes_generation_and_recovery(tmp_path, monkeypatch):
    from resolveos.agent import groq, local_guard

    org = uuid4()
    cfg = config(tmp_path, org, guard_backend="local", campaign="validation")
    ledger = Ledger(cfg.options)
    calls = []

    async def forbid_external(key, body, seconds):
        # The first call to reach the network boundary must already have a completed screen.
        with ledger.snapshot() as db:
            assert (
                db.execute("SELECT outcome FROM local_screens ORDER BY id DESC").fetchone()[0]
                == "benign"
            )
        assert body["model"] != GUARD
        calls.append(body["model"])
        raise Failure(503, "test_transport_blocked")

    monkeypatch.setattr(groq, "exchange", forbid_external)
    cfg.options = cfg.options.model_copy(update={"retries": 0})
    agent = MultiModel(cfg, org)
    req = request(BENIGN["request"])
    with monkeypatch.context() as m:
        m.setattr(local_guard, "RECEIPT", tmp_path / "missing")
        denied = await agent.generate(req)
        assert denied.error == "local_guard_unavailable" and not calls
    hostile = await agent.generate(request(ATTACK))
    assert hostile.error == "suspicious_content" and not calls
    result = await agent.generate(req)
    assert calls and result.checks["guard"] == "passed"
    assert result.checks["local_screening"]["sources"][0]["outcome"] == "benign"
