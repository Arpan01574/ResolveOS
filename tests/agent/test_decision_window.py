import json
from uuid import uuid4

import pytest

from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.routing import (
    DECISION_PLAN,
    REPAIR_FLOORS,
    DecisionScope,
    Options,
    Resolution,
    Task,
)


def test_single_resolution_decision_grant(tmp_path):
    scope = DecisionScope(organization=uuid4(), issue=uuid4(), interrupted=uuid4())
    opts = Options(
        ledger=tmp_path / "l",
        decision_scope=scope,
        campaign="original",
        repair_campaign="specialist",
        campaign_calls=80,
        recovery_stop=80,
        campaign_tokens=250000,
    )
    ledger = Ledger(opts)
    resolution = Resolution(id=uuid4(), decision_scope=scope)
    with ledger.transaction() as db:
        db.execute(
            "INSERT INTO campaign_policy VALUES (?,?,?,?)",
            ("original", 80, 250000, json.dumps(REPAIR_FLOORS)),
        )
        for role, n in (
            (Task.SCREEN, 52),
            (Task.SELECT, 4),
            (Task.REASON, 9),
            (Task.SAFETY, 3),
            (Task.VERIFY, 3),
        ):
            db.executemany(
                "INSERT INTO calls(id,campaign,resolution,task,reserved_input,reserved_output,tokens,created,model,status,outcome,attempt) VALUES(?,?,?,?,1,1,2,0,?,200,'validated',0)",
                [
                    (str(uuid4()), "original", str(uuid4()), role, opts.targets(role)[0])
                    for _ in range(n)
                ],
            )
        db.execute("CREATE TABLE provider_checks(campaign TEXT)")
        db.execute("INSERT INTO provider_checks VALUES ('original')")
        with pytest.raises(Blocked, match="decision_authorization"):
            ledger.allowance(db)
        db.execute(
            "CREATE TABLE IF NOT EXISTS decision_grants(campaign TEXT PRIMARY KEY, binding TEXT NOT NULL, original_cap INTEGER NOT NULL, extension INTEGER NOT NULL, start_debits INTEGER NOT NULL, resolution TEXT UNIQUE, approved TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO decision_grants VALUES(?,?,80,19,72,NULL,'local approval')",
            ("original", ledger.decision_binding()),
        )
        limits = ledger.allowance(db)
        assert (
            limits["request_limit"] == 99
            and limits["stage_requests"] == 20
            and limits["stage_units"] == 49168
        )
        other = scope.model_copy(update={"issue": uuid4()})
        with pytest.raises(Blocked, match="decision_authorization"):
            Ledger(opts.model_copy(update={"decision_scope": other})).allowance(db)

    def reserve(r, t, route="observation", attempt=0):
        return ledger.reserve(r, uuid4(), opts.targets(t)[0], t, route, 100, 16, attempt)

    with pytest.raises(Blocked, match="decision_allocation"):
        reserve(resolution, Task.REPAIR)
    with pytest.raises(Blocked, match="decision_allocation"):
        reserve(resolution, Task.REASON, "claim_correction")
    with pytest.raises(Blocked, match="decision_allocation"):
        reserve(resolution, Task.SCREEN, attempt=1)
    reserve(resolution, Task.SCREEN)
    with pytest.raises(Blocked, match="decision_consumed"):
        reserve(resolution.model_copy(update={"id": uuid4()}), Task.SCREEN)
    for _ in range(13):
        reserve(resolution, Task.SCREEN)
    with pytest.raises(Blocked, match="decision_allocation"):
        reserve(resolution, Task.SCREEN)
    reserve(resolution, Task.REASON, "scoped_classification")
    with pytest.raises(Blocked, match="decision_allocation"):
        reserve(resolution, Task.REASON, "scoped_classification")
    reserve(resolution, Task.REASON, "claim_correction")
    reserve(resolution, Task.VERIFY)
    reserve(resolution, Task.SAFETY)
    reserve(resolution, Task.SUMMARY)
    reserve(resolution, Task.VERIFY)
    for task in DECISION_PLAN:
        with pytest.raises(Blocked, match="decision_allocation"):
            reserve(resolution, task)
    with ledger.snapshot() as db:
        assert (
            db.execute(
                "select count(*) from calls where resolution=?", (str(resolution.id),)
            ).fetchone()[0]
            == 20
        )
        row = db.execute("select requests,floors from campaign_policy").fetchone()
        assert row[0] == 80 and json.loads(row[1]) == REPAIR_FLOORS
        assert not db.execute("select 1 from calls where campaign='specialist'").fetchone()


def test_followup_keeps_first_window_closed(tmp_path):
    old = uuid4()
    scope = DecisionScope(organization=uuid4(), issue=uuid4(), interrupted=old)
    cfg = Options(
        ledger=tmp_path / "ledger",
        campaign="start",
        campaign_calls=80,
        campaign_tokens=250000,
        recovery_stop=80,
        repair_campaign="reserved",
        decision_scope=scope,
    )
    ledger = Ledger(cfg)
    earlier = Ledger(
        cfg.model_copy(update={"decision_scope": scope.model_copy(update={"interrupted": uuid4()})})
    )
    with ledger.transaction() as db:
        db.execute("INSERT INTO campaign_policy VALUES ('start',80,250000,'{}')")
        db.execute(
            "CREATE TABLE IF NOT EXISTS decision_grants(campaign TEXT PRIMARY KEY, binding TEXT NOT NULL, original_cap INTEGER NOT NULL, extension INTEGER NOT NULL, start_debits INTEGER NOT NULL, resolution TEXT UNIQUE, approved TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO decision_grants VALUES ('start',?,80,19,72,?,'first')",
            (earlier.decision_binding(), str(old)),
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS decision_followups(campaign TEXT PRIMARY KEY, binding TEXT NOT NULL, previous TEXT NOT NULL, extension INTEGER NOT NULL, start_debits INTEGER NOT NULL, resolution TEXT UNIQUE, approved TEXT NOT NULL)"
        )
        db.execute(
            "INSERT INTO decision_followups VALUES ('start',?,?,14,86,NULL,'second')",
            (ledger.decision_binding(), str(old)),
        )
        db.executemany(
            "INSERT INTO calls(id,campaign,resolution,task,tokens,reserved_input,reserved_output,model,created) VALUES(?,'start',?,'screen',2,1,1,'fixture',0)",
            [(str(uuid4()), str(old) if i < 14 else "previous") for i in range(86)],
        )
        assert ledger.allowance(db)["request_limit"] == 113
        with pytest.raises(Blocked, match="decision_authorization"):
            earlier.allowance(db)
        db.execute("UPDATE decision_followups SET extension=15")
        with pytest.raises(Blocked, match="decision_authorization"):
            ledger.allowance(db)
        db.execute("UPDATE decision_followups SET extension=14")
    r = Resolution(id=uuid4(), decision_scope=scope)
    ledger.reserve(r, uuid4(), cfg.targets(Task.SCREEN)[0], Task.SCREEN, "objective", 50, 16)
    with ledger.snapshot() as db:
        assert db.execute("SELECT resolution from decision_grants").fetchone()[0] == str(old)
        assert db.execute("SELECT resolution from decision_followups").fetchone()[0] == str(r.id)
        with pytest.raises(Blocked, match="decision_consumed"):
            ledger.allowance(db)


def test_only_time_limited_header_is_staged(tmp_path):
    import time

    from resolveos.agent.routing import GUARD

    cfg = Options(
        ledger=tmp_path / "quota",
        campaign="engineering",
        protect_repair=True,
        campaign_calls=80,
        campaign_tokens=250000,
        tools=10,
        calls=14,
        assessments=8,
        scans=48,
    )
    ledger = Ledger(cfg)
    with ledger.transaction() as db:
        db.execute(
            "INSERT INTO state(model,remaining_requests,reset_requests) VALUES(?,?,?)",
            (GUARD, 54, time.time() + 3600),
        )
    with pytest.raises(Blocked, match="provider_limit"):
        ledger.preflight(readonly=True, shared_daily=DECISION_PLAN)
    assert (
        ledger._preflight(
            True, None, True, None, DECISION_PLAN, verifier=False, decision_headers=True
        )["requests"]
        == 86
    )
    with ledger.transaction() as db:
        db.execute("UPDATE state SET remaining_requests=40")
    with pytest.raises(Blocked, match="provider_limit"):
        ledger.preflight(readonly=True)
    with ledger.transaction() as db:
        db.execute("UPDATE state SET remaining_requests=13")
    with pytest.raises(Blocked, match="provider_limit"):
        ledger._preflight(
            True, None, True, None, DECISION_PLAN, verifier=False, decision_headers=True
        )
    with ledger.transaction() as db:
        db.execute("UPDATE state SET remaining_requests=95")
        db.execute(
            "INSERT INTO prior VALUES(?,?,?,1,?)",
            ("held", GUARD, time.time() + 3600, cfg.quota(GUARD)[3] - 60 * 512),
        )
    with pytest.raises(Blocked, match="daily_exhausted"):
        ledger._preflight(
            True, None, True, None, DECISION_PLAN, verifier=False, decision_headers=True
        )
