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


def test_format_correction_requires_the_exact_charge_and_no_other_transmissions(tmp_path):
    ledger = Ledger(repair_options(tmp_path))
    run, rejected, pending = uuid4(), uuid4(), uuid4()
    receipt = str(uuid4())
    args = (run, rejected, pending, receipt, ROUTINE, Task.CLASSIFY, "json_validate_failed")
    insert = """INSERT INTO calls(id,model,campaign,resolution,correlation,created,tokens,
                status,outcome,task,attempt,reserved_input,reserved_output)
                VALUES(?,?,'isolated',?,?,1,100,400,'json_validate_failed',?,0,85,15)"""
    with ledger.transaction() as db:
        db.execute(insert, (receipt, ROUTINE, str(run), str(rejected), Task.CLASSIFY))
    ledger.require_format_receipt(*args)
    with pytest.raises(Blocked, match="reconciliation_required"):
        ledger.require_format_receipt(*args[:4], PRIMARY, *args[5:])
    with ledger.transaction() as db:
        db.execute(insert, (str(uuid4()), ROUTINE, str(uuid4()), str(pending), Task.CLASSIFY))
    with pytest.raises(Blocked, match="reconciliation_required"):
        ledger.require_format_receipt(*args)


def test_first_request_cannot_be_renewed_after_a_different_attempt(tmp_path):
    ledger = Ledger(repair_options(tmp_path))
    run, prior, action = uuid4(), uuid4(), uuid4()
    with ledger.transaction() as db:
        db.execute(
            """INSERT INTO calls(id,model,campaign,resolution,correlation,created,tokens,status,outcome)
            VALUES(?,?,?,?,?,?,?,400,'json_validate_failed')""",
            (str(uuid4()), ROUTINE, "isolated", str(run), str(prior), 1, 100),
        )
    with pytest.raises(Blocked, match="reconciliation_required"):
        ledger.require_unsent(run, action, initial=True)
    with pytest.raises(Blocked, match="reconciliation_required"):
        ledger.require_unsent(run, prior)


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
    # Reconciliation adjusts metered tokens only. The 108 historical Qwen
    # requests still exceed today's 100 RPD until the rolling window clears.
    with pytest.raises(Blocked, match="daily_exhausted"):
        ledger.preflight(readonly=True)
    historical = Ledger(opts.model_copy(update={"quotas": {SECONDARY: (30, 1000, 8000, 200000)}}))
    assert historical.preflight(readonly=True)["requests"] == 66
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


async def test_deferred_transport_changes_only_proposal_envelope(tmp_path, monkeypatch):
    session = Session(
        SecretStr("fixture"),
        repair_options(tmp_path, guard_backend="local"),
        Resolution(id=uuid4(), format_retry=True),
        uuid4(),
    )
    bodies = []

    async def emit(self, model, task, route, body, parse, *args):
        bodies.append(body)
        return parse("{}")

    monkeypatch.setattr(Session, "one", emit)
    for task in (Task.CLASSIFY, Task.VERIFY, Task.SAFETY):
        await session.ask(
            task, "retry", "synthetic", "validate", {"required": ["reason"]}, 300, json.loads
        )
    assert [b["response_format"]["type"] for b in bodies] == [
        "json_object",
        "json_schema",
        "json_schema",
    ]
    assert bodies[0]["model"] == ROUTINE and bodies[1]["model"] == SECONDARY
    assert all("tools" not in b for b in bodies)


def test_format_recovery_rejects_uncertain_or_adverse_verdicts():
    from resolveos.agent.intake import declined_format

    call = dict(
        status=400,
        task="classification",
        outcome="json_validate_failed",
        response_format="json_schema",
    )

    def allowed(**changes):
        return declined_format(dict(invocations=[call | changes], checks=dict(sent=False)))

    assert allowed()
    assert not allowed(status=200)
    assert not allowed(task="verification")
    assert not allowed(outcome="safety_denied")
    assert not allowed(response_format="json_object")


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


@pytest.mark.parametrize(
    "status,cached,discount",
    [(200, 256, 256), (200, None, 0), (200, True, 0), (200, 501, 0), (429, 256, 0)],
)
def test_confirmed_cache_only_reduces_rolling_tokens(tmp_path, status, cached, discount):
    opts = repair_options(tmp_path)
    ledger = Ledger(opts)
    ledger.preflight()
    run_id = uuid4()
    ticket = ledger.reserve(Resolution(id=run_id), uuid4(), PRIMARY, Task.REASON, "first", 650, 200)
    cap = opts.quota(PRIMARY)[3]
    left = ledger.finish(ticket, "rejected", status, 1, {}, 500, 75, cached=cached)
    assert left == cap - 575 + discount
    with ledger.snapshot() as db:
        assert db.execute("SELECT tokens FROM rolling_calls").fetchone()[0] == 575 - discount
        balance = ledger.inspect_campaign(db)
        assert balance["reservation_left"] == 250000 - 850
        assert balance["requests_left"] == 79
    (row,) = ledger.history(run_id)
    assert row["tokens"] == 575 and row["outcome"] == "rejected"
    if discount:
        with ledger.transaction() as db:
            db.execute("UPDATE prompt_cache_usage SET stamp=stamp+1")
        with ledger.snapshot() as db:
            assert db.execute("SELECT tokens FROM rolling_calls").fetchone()[0] == 575
