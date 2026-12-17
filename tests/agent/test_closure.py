"""Offline invariants of the live path. No credentials, DNS or provider requests."""

from uuid import uuid4

import pytest
from pydantic import SecretStr

from resolveos.agent.dispatch import Session
from resolveos.agent.orchestration import MultiModel, compact, engineering_route
from resolveos.agent.quota import Blocked, DailyExhausted, Ledger
from resolveos.agent.routing import (
    GUARD,
    PRIMARY,
    ROUTINE,
    SECONDARY,
    Options,
    Resolution,
    Task,
)
from resolveos.agent.screening import Screen, chunks
from resolveos.core.errors import Failure

from .test_orchestration import config, request, stub


def repair_options(tmp_path, **overrides):
    settings = dict(
        campaign="isolated",
        ledger=tmp_path / "ledger",
        calls=16,
        tools=14,
        assessments=8,
        scans=64,
        campaign_calls=80,
        campaign_tokens=250000,
    )
    return Options(**(settings | overrides))


async def test_screen_cache_across_checkpoints(tmp_path, monkeypatch):
    org = uuid4()
    clock = 30.0
    monkeypatch.setattr("resolveos.agent.screening.monotonic", lambda: clock)
    calls = stub(monkeypatch, lambda model, text: "0.01")
    cfg = config(tmp_path, org, cache_seconds=10).options
    res = Resolution(id=uuid4(), visibility="engineer")
    text = "Verify these figures. " * 14
    windows = len(list(chunks(text)))
    assert windows > 1

    async def screen(scope=org, resolution=res, options=cfg, origin="message", body=text, ctx="a"):
        session = Session(SecretStr("fixture"), options, resolution, uuid4())
        await Screen(scope).inspect(session, origin, body, context=ctx)
        return session.checks

    assert (await screen())["screen_misses"] == 1
    assert await screen() == {"screen_hits": 1, "screen_avoided": windows}
    assert calls == [GUARD] * windows
    for change in [
        {"scope": uuid4()},
        {"resolution": res.model_copy(update={"visibility": "requester"})},
        {"resolution": res.model_copy(update={"id": uuid4()})},
        {"origin": "observation"},
        {"body": text + " "},
        {"ctx": "b"},
        {"options": cfg.model_copy(update={"guard_revision": "new"})},
        {"options": cfg.model_copy(update={"guard_policy": "changed"})},
        {"options": cfg.model_copy(update={"threshold": 0.7})},
        {"options": cfg.model_copy(update={"cache_seconds": 0})},
    ]:
        before = len(calls)
        assert (await screen(**change))["screen_misses"] == 1
        assert len(calls) - before >= windows
    clock += 10
    assert (await screen())["screen_misses"] == 1


async def test_no_cached_partial_or_hostile_content(tmp_path, monkeypatch):
    org = uuid4()
    cfg = config(tmp_path, org).options
    calls = stub(monkeypatch, lambda model, text: "1" if "unsafe" in text else "0")
    s = Session(SecretStr("fixture"), cfg, Resolution(id=uuid4()), uuid4())
    original = "x" * 260
    await Screen(org).inspect(s, "message", original)
    for _ in range(2):
        before = len(calls)
        with pytest.raises(Failure, match="suspicious_content"):
            await Screen(org).inspect(s, "message", original + "unsafe")
        assert len(calls) - before == len(list(chunks(original + "unsafe")))
    assert s.checks["guard"] == "quarantined" and set(calls) == {GUARD}


async def test_insufficient_scans_stop_generation(tmp_path, monkeypatch):
    org = uuid4()
    cfg = config(tmp_path, org, scans=1)
    calls = stub(monkeypatch, lambda model, text: "0")
    req = request("Read the attached note " * 20)
    for _ in range(2):
        result = await MultiModel(cfg, org).generate(req)
        assert result.error == "screen_budget" and not result.text
        assert not result.checks.get("screen_hits")
    assert calls == [GUARD]


def test_preflight_conserves_every_slot(tmp_path):
    opts = repair_options(tmp_path)
    ledger = Ledger(opts)
    assert ledger.preflight() == {"requests": 66, "reserved_tokens": 120576}
    with ledger.transaction() as db:
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0
        db.execute("INSERT INTO prior VALUES ('prior',?,?,?,?)", (PRIMARY, 9999999999, 1, 165792))
    with pytest.raises(Blocked, match="daily_exhausted"):
        ledger.preflight()
    with ledger.transaction() as db:
        assert db.execute("SELECT count(*) FROM prior").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0


@pytest.mark.parametrize(
    "override,reason",
    [
        ({"campaign_calls": 65}, "campaign_allocation"),
        ({"campaign_tokens": 120575}, "campaign_allocation"),
        ({"scans": 32}, "repair_budget"),
        ({"assessments": 3}, "repair_budget"),
        ({"quotas": {GUARD: (30, 47, 15000, 500000)}}, "daily_exhausted"),
        ({"quotas": {SECONDARY: (30, 1, 7999, 200000)}}, "request_too_large"),
    ],
)
def test_preflight_budget_failures(tmp_path, override, reason):
    with pytest.raises(Blocked, match=reason):
        Ledger(repair_options(tmp_path, **override)).preflight()


def test_preflight_reports_all_daily_deficits_without_spending(tmp_path, monkeypatch):
    now = 100000
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: now)
    ledger = Ledger(repair_options(tmp_path))
    with ledger.transaction() as db:
        db.execute("INSERT INTO prior VALUES ('old',?,?,?,?)", (ROUTINE, now - 1, 1, 9000))
        db.execute("INSERT INTO prior VALUES ('active',?,?,?,?)", (ROUTINE, now + 10, 1, 139000))
        daily_requests = ledger.options.quota(PRIMARY)[1]
        db.execute(
            "INSERT INTO prior VALUES ('requests',?,?,?,?)",
            (PRIMARY, now + 50.2, daily_requests - 3, 1),
        )
        db.execute(
            "INSERT INTO calls (id,model,created,tokens) VALUES ('charge',?,?,?)",
            (ROUTINE, now - 86400 + 30, 5000),
        )
    before = ledger.options.ledger.read_bytes()
    with pytest.raises(DailyExhausted) as error:
        ledger.preflight()
    assert ledger.options.ledger.read_bytes() == before
    exc = error.value
    assert set(exc.models) == {ROUTINE, PRIMARY}
    first, second = exc.models[ROUTINE], exc.models[PRIMARY]
    assert (first.units_left, first.units_needed) == (36000, 40000)
    assert first.eligible_utc.timestamp() == now + 10
    assert (second.requests_left, second.requests_needed) == (3, 4)
    assert exc.eligible_utc == second.eligible_utc
    assert exc.delay == 51
    now += 51
    assert ledger.preflight() == {"requests": 66, "reserved_tokens": 120576}


def test_preflight_accounts_for_debt_and_impossible_limits(tmp_path, monkeypatch):
    now = 100000
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: now)
    ledger = Ledger(repair_options(tmp_path, quotas={GUARD: (30, 47, 15000, 500000)}))
    with ledger.transaction() as db:
        db.execute("INSERT INTO prior VALUES ('a',?,?,?,?)", (PRIMARY, now + 20, 1, 50000))
        db.execute("INSERT INTO prior VALUES ('b',?,?,?,?)", (PRIMARY, now + 50, 1, 147000))
        db.execute(
            "INSERT INTO calls (id,model,created,tokens) VALUES ('recent',?,?,?)",
            (PRIMARY, now - 86400 + 40, 2000),
        )
    with pytest.raises(DailyExhausted) as error:
        ledger.preflight()
    exc = error.value
    assert exc.models[PRIMARY].units_left == 0
    assert exc.models[PRIMARY].eligible_utc.timestamp() == now + 40
    assert exc.models[GUARD].eligible_utc is None
    assert exc.eligible_utc is None


def test_allocations_survive_reopen_and_cannot_be_taken_by_screens(tmp_path):
    opts = repair_options(
        tmp_path,
        campaign_calls=3,
        campaign_tokens=16512,
        allocations={Task.REPAIR: 1, Task.VERIFY: 1},
    )
    run = Resolution(id=uuid4())
    ledger = Ledger(opts)
    ledger.reserve(run, uuid4(), GUARD, Task.SCREEN, "user", 496, 16)
    other = Ledger(repair_options(tmp_path))
    with pytest.raises(Blocked, match="campaign_allocation"):
        other.reserve(run, uuid4(), GUARD, Task.SCREEN, "user", 496, 16)
    other.reserve(run, uuid4(), PRIMARY, Task.REPAIR, "edit", 7100, 900)
    other.reserve(run, uuid4(), SECONDARY, Task.VERIFY, "review", 7100, 900)
    with pytest.raises(Blocked, match="campaign_exhausted"):
        other.reserve(run, uuid4(), GUARD, Task.SCREEN, "user", 496, 16)
    with pytest.raises(Blocked, match="campaign_changed"):
        Ledger(repair_options(tmp_path, campaign="different")).preflight(starting=False, run=run.id)


def test_repair_roles_preserve_independence():
    opts = Options()
    assert opts.targets(Task.REPAIR) == (PRIMARY,)
    assert opts.targets(Task.SELECT) == (ROUTINE, PRIMARY)
    assert opts.targets(Task.VERIFY) == (SECONDARY,)
    data = {"tools": [{"name": "inspect_symbol"}], "untrusted": {"recent": []}}
    assert engineering_route(data)[0] == Task.SELECT
    data["untrusted"]["recent"] = [
        dict(status="SUCCEEDED", decision={"action": {"tool": "inspect_symbol"}})
    ]
    assert engineering_route(data)[0] == Task.REASON
    data["tools"].append({"name": "candidate"})
    assert engineering_route(data)[0] == Task.REPAIR


def test_retrieval_compaction_preserves_untrusted_text_and_scope():
    hit = dict(
        score=0.5,
        semantic=0.1,
        exact=False,
        lexical=None,
        body="quoted input",
        state="conflict",
        starts="2026-01-01",
        similarity="untrusted text",
        truncated=True,
    )
    obs = {"data": {"hits": [hit]}}
    data = {
        "untrusted": {
            "objective": "reports",
            "recent": [
                dict(decision={"action": {"tool": "archive"}}, status="SUCCEEDED", observation=obs)
            ],
        },
        "tools": [],
        "schemas": {},
    }
    row = compact(data)["untrusted"]["recent"][0]["observation"]["data"]["hits"][0]
    assert row == {
        k: v for k, v in hit.items() if k not in {"score", "semantic", "exact", "lexical"}
    }
    assert obs["data"]["hits"][0]["score"] == 0.5


async def test_wait_does_not_exceed_decision_deadline(tmp_path, monkeypatch):
    from time import monotonic

    attempts = []

    async def blocked(self, model, *args):
        attempts.append(model)
        raise Blocked("provider_limit", 45)

    monkeypatch.setattr(Session, "one", blocked)
    s = Session(
        SecretStr("fixture"),
        repair_options(tmp_path),
        Resolution(id=uuid4()),
        uuid4(),
        pace_until=monotonic() + 1,
    )
    with pytest.raises(Failure, match="quota_wait_exhausted"):
        await s.ask(Task.REASON, "complex", "data", "instructions", {"type": "object"}, 300, str)
    assert attempts == [PRIMARY] and s.checks["quota_delay_ms"] == 45000


async def test_rolling_wait_rechecks_authority_before_any_retry(tmp_path, monkeypatch):
    from time import monotonic

    checks = []

    async def authorize(run, correlation):
        checks.append((run, correlation))
        if len(checks) == 2:
            raise Failure(403, "inactive")

    def rolling_limit(*args):
        if len(checks) > 1:
            pytest.fail("Reservation attempted after cancellation")
        raise Blocked("minute_exhausted", 0.01)

    monkeypatch.setattr(Ledger, "reserve", rolling_limit)
    s = Session(
        SecretStr("fixture"),
        repair_options(tmp_path),
        Resolution(id=uuid4()),
        uuid4(),
        authorize=authorize,
        pace_until=monotonic() + 4,
    )
    with pytest.raises(Failure, match="inactive"):
        await s.ask(Task.REASON, "complex", "data", "instructions", {"type": "object"}, 300, str)
    assert checks == [(s.resolution.id, s.correlation)] * 2
    assert not s.events and s.checks["quota_wait_ms"] == 110


async def test_mixed_fields_are_all_screened(tmp_path, monkeypatch):
    org = uuid4()
    calls = stub(monkeypatch, lambda model, text: "1" if "unsafe" in text else "0")
    result = await MultiModel(config(tmp_path, org), org).generate(
        request(memory=[{"body": "safe", "content": "unsafe"}])
    )
    assert result.error == "suspicious_content" and calls == [GUARD] * 3
