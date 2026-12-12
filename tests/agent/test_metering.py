"""Read-only readiness and reconciliation regressions on private temporary ledgers."""

import json
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from evaluation_fixtures.agent.reconcile import reconcile
from resolveos.agent.dispatch import Session
from resolveos.agent.gateway import Config
from resolveos.agent.groq import rejection
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.readiness import catalog, diagnostics
from resolveos.agent.routing import GUARD, PRIMARY, ROUTINE, SECONDARY, Resolution, Task
from resolveos.core.errors import Failure
from tests.agent.test_closure import repair_options


def test_historical_metering_keeps_original_and_unresolved_charges(tmp_path, monkeypatch):
    now = 1797125000
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: now)
    monkeypatch.setattr("resolveos.agent.readiness.time", lambda: now)
    opts = repair_options(tmp_path)
    ledger = Ledger(opts)
    with ledger.transaction() as db:
        for model, n, tokens in [(PRIMARY, 31, 165792), (ROUTINE, 17, 173495), (GUARD, 4, 165)]:
            db.execute(
                "INSERT INTO prior VALUES (?,?,?,?,?)",
                ("20261213-" + model, model, now + 300, n, tokens),
            )
        for i in range(104):
            db.execute(
                "INSERT INTO calls (id,model,campaign,created,tokens,status) VALUES(?,?,?,?,?,200)",
                (str(i), SECONDARY, "phase55_1213", now - 2000, 375 if i else 484),
            )
        for stamp, n in [
            (1797118069, 1277),
            (1797124630, 5497),
            (1797124757, 6457),
            (1797124817, 6144),
        ]:
            db.execute(
                "INSERT INTO calls(id,model,campaign,created,tokens,status,outcome) VALUES(?,?,?,?,?,400,'json_validate_failed')",
                (str(stamp), SECONDARY, "phase55_1213", stamp, n),
            )
    with pytest.raises(Blocked, match="daily_exhausted"):
        ledger.preflight()
    with pytest.raises(ValueError):
        reconcile(ledger, b"unapproved export", True)
    assert reconcile(ledger, None, True) == reconcile(ledger, None, True)
    assert ledger.preflight(readonly=True)["requests"] == 66
    with ledger.snapshot() as db:
        assert db.execute("SELECT count(*) FROM metering_audit").fetchone()[0] == 7
        assert db.execute("SELECT sum(tokens) FROM calls").fetchone()[0] == 58484
        assert db.execute("SELECT sum(tokens) FROM rolling_calls").fetchone()[0] == 47297
        assert db.execute("SELECT sum(tokens) FROM prior").fetchone()[0] == 339452
        assert db.execute("SELECT sum(tokens) FROM rolling_prior").fetchone()[0] == 186313
    ticket = ledger.reserve(
        Resolution(id=uuid4()), uuid4(), PRIMARY, Task.REASON, "first", 6000, 1000
    )
    assert ticket.remaining == 180000 - 131769 - 7000
    assert ledger.finish(ticket, "validated", 200, 1, {}, 2000, 500) == 180000 - 131769 - 2500
    now += 301
    assert (
        diagnostics(Config(_env_file=None, options=opts))["remaining"][PRIMARY]["units"] == 177500
    )


@pytest.mark.parametrize(
    "status,expected",
    [
        (200, "authenticated"),
        (400, "invalid_request"),
        (401, "authentication_rejected"),
        (429, "provider_rate_limit"),
    ],
)
def test_catalog_and_current_preflight_share_campaign(tmp_path, monkeypatch, status, expected):
    opts = repair_options(tmp_path, campaign_calls=67)
    ledger = Ledger(opts)
    ledger.preflight()
    cfg = Config(_env_file=None, options=opts, GROQ_API_KEY=SecretStr("private-test-value"))

    def get(url, **kwargs):
        assert (
            url.endswith("/models") and not kwargs["trust_env"] and not kwargs["follow_redirects"]
        )
        return httpx.Response(status, json={"data": [{"id": PRIMARY}]})

    monkeypatch.setattr(httpx, "get", get)
    assert diagnostics(cfg)["credential"] == "loaded_unverified"
    assert catalog(cfg)["result"] == expected
    before = opts.ledger.read_bytes()
    result = diagnostics(cfg)
    assert result["credential"] == expected and result["requests"] == 1
    assert result["provider"] == "disabled" and result["engineering"] == "capacity_available"
    assert opts.ledger.read_bytes() == before and "private-test-value" not in str(result)
    cfg.groq_key = SecretStr("different-test-value")
    assert diagnostics(cfg)["credential"] == "loaded_unverified"
    with pytest.raises(Blocked, match="campaign_allocation"):
        catalog(cfg)
    assert diagnostics(cfg)["requests"] == 1
    cfg.groq_key = None
    assert diagnostics(cfg)["credential"] == "missing"


async def test_invalid_verification_retry_has_fresh_guidance_and_same_gate(tmp_path, monkeypatch):
    session = Session(
        SecretStr("fixture"), repair_options(tmp_path, retries=1), Resolution(id=uuid4()), uuid4()
    )
    bodies = []

    async def fail(self, model, task, route, body, *args):
        bodies.append(body)
        assert model == SECONDARY
        raise Failure(503, "json_validate_failed")

    monkeypatch.setattr(Session, "one", fail)
    with pytest.raises(Failure, match="json_validate_failed"):
        await session.ask(
            Task.VERIFY,
            "evidence_required",
            "scoped evidence",
            "independent",
            {"required": ["supporting"]},
            500,
            json.loads,
        )
    a, b = bodies
    assert a["response_format"]["type"] == "json_schema"
    assert b["response_format"] == {"type": "json_object"}
    assert a["messages"][1] == b["messages"][1] and a["messages"][0] != b["messages"][0]
    assert "supporting" in b["messages"][0]["content"]
    assert (
        rejection(httpx.Response(400, json={"error": {"message": "rate limit exceeded"}})).error
        == "rate_limit"
    )
