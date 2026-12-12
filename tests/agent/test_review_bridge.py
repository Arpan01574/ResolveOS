import json
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from evaluation_fixtures.agent.reviewer import INTAKE, RECOVERY, check
from resolveos.agent import groq
from resolveos.agent.contracts import Decision, Finish
from resolveos.agent.dispatch import Session
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.routing import GUARD, SECONDARY, Resolution, Task, select
from resolveos.agent.screening import check_review, review_input, review_schema, verify
from resolveos.core.errors import Failure
from tests.agent.test_closure import repair_options
from tests.agent.test_dispatch import ok
from tests.agent.test_orchestration import config, stub

GOOD = dict(supporting=["s1"], missing=[], contradictions=[], unsupported=[])


def proposal(source):
    return Decision(
        summary="Local observation",
        evidence=[source],
        action=Finish(kind="RESPOND", destination="requester", next_step="Inform requester"),
    )


def test_evidence_projection_keeps_contradictions_but_restricts_references():
    source = UUID(int=2)
    visible = {str(source): {"units": 2}, str(UUID(int=1)): {"units": 3}}
    text, refs = review_input(proposal(source), visible)
    assert str(source) not in text
    assert json.loads(text)["sources"] == {"s1": {"units": 3}, "s2": {"units": 2}}
    assert (text, refs) == review_input(proposal(source), dict(reversed(visible.items())))
    assert refs == {"s2": source}
    assert check_review(json.dumps(GOOD | {"supporting": ["s2"]}), refs).supporting == [source]
    for invalid in (["s1"], ["s2", "s2"], [str(source)], []):
        with pytest.raises(Failure):
            check_review(json.dumps(GOOD | {"supporting": invalid}), refs)
    with pytest.raises(Failure):
        review_input(proposal(uuid4()), visible)
    for field in GOOD:
        with pytest.raises(ValidationError):
            check_review(json.dumps({k: v for k, v in GOOD.items() if k != field}), refs)
    for invalid_values in (
        {"supporting": [1]},
        {"extra": "x"},
        {"missing": ["a" * 401]},
        {"unsupported": ["x"] * 7},
    ):
        with pytest.raises(ValidationError):
            check_review(json.dumps(GOOD | invalid_values), refs)
    assert "enum" not in json.dumps(review_schema())


@pytest.mark.parametrize("invalid", [False, True])
async def test_same_review_object_retry_fails_closed(tmp_path, monkeypatch, invalid):
    opts = repair_options(tmp_path)
    session = Session(SecretStr("test"), opts, Resolution(id=uuid4()), uuid4())
    bodies = []

    async def exchange(key, body, seconds):
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(
                400,
                json={"error": {"code": "json_validate_failed", "failed_generation": "private"}},
            )
        raw = json.dumps(GOOD)
        if invalid:
            raw = '{"missing":["hidden"],' + raw[1:]
        return ok(SECONDARY, raw)

    monkeypatch.setattr(groq, "exchange", exchange)
    source = uuid4()
    check_call = verify(session, "primary", proposal(source), {str(source): {"units": 2}})
    if invalid:
        with pytest.raises(Failure, match="invalid_response"):
            await check_call
        assert "verified_by" not in session.checks
    else:
        await check_call
        assert session.checks["supporting"] == [str(source)]
    assert [b["response_format"]["type"] for b in bodies] == ["json_schema", "json_object"]
    assert all(b["reasoning_effort"] == "none" and b["model"] == SECONDARY for b in bodies)
    assert len(session.events) == 2 and "private" not in str(session.events)
    with pytest.raises(Failure, match="independent_verifier_unavailable"):
        await verify(session, SECONDARY, proposal(source), {str(source): {}})


@pytest.mark.parametrize("wrong", [False, True])
async def test_review_check_budget_and_negative_control(tmp_path, monkeypatch, wrong):
    org = uuid4()
    cfg = config(tmp_path, org)
    cfg.options = repair_options(tmp_path, protect_repair=True)
    ledger = Ledger(cfg.options)
    assert ledger.preflight(intake=INTAKE)["requests"] == 70
    assert ledger.preflight(intake=INTAKE, shared_daily=RECOVERY)["requests"] == 100
    previous = Ledger(
        repair_options(tmp_path, campaign="earlier", recovery_stop=47, repair_campaign="isolated")
    )
    with previous.snapshot() as db, pytest.raises(Blocked, match="review_check_required"):
        previous.require_review_check(db, org)

    def answer(model, text):
        if model == GUARD:
            return "0.01"
        if not wrong and "19 units" in text:
            return GOOD | {"supporting": [], "contradictions": ["Different quantity"]}
        return GOOD

    calls = stub(monkeypatch, answer)
    if wrong:
        with pytest.raises(Failure, match="review_calibration_failed"):
            await check(cfg, org)
    else:
        assert (await check(cfg, org))["requests"] == 3
    assert calls == [GUARD, SECONDARY, SECONDARY]
    with previous.snapshot() as db:
        if wrong:
            with pytest.raises(Blocked, match="review_check_required"):
                previous.require_review_check(db, org)
        else:
            previous.require_review_check(db, org)
            with pytest.raises(Blocked, match="review_check_required"):
                previous.require_review_check(db, uuid4())
    with pytest.raises(Blocked, match="minute_exhausted"):
        ledger.preflight()
    from time import time

    after_minute = time() + 61
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: after_minute)
    assert ledger.preflight()["requests"] == 66
    with pytest.raises(Blocked):
        await check(cfg, org)
    assert len(calls) == 3


def test_reserve_engineering_after_intake_even_after_restart(tmp_path):
    ledger = Ledger(repair_options(tmp_path, protect_repair=True))
    r = Resolution(id=uuid4())
    for _ in range(14):
        ledger.reserve(r, uuid4(), GUARD, Task.SCREEN, "fixture", 496, 16)
    ledger = Ledger(repair_options(tmp_path))
    with pytest.raises(Blocked, match="campaign_allocation"):
        ledger.reserve(r, uuid4(), GUARD, Task.SCREEN, "fixture", 496, 16)
    assert ledger.preflight()["requests"] == 66
    eng = Resolution(id=uuid4(), engineering=True)
    ledger.reserve(eng, uuid4(), GUARD, Task.SCREEN, "fixture", 496, 16)
    with pytest.raises(Blocked, match="campaign_allocation"):
        ledger.reserve(
            Resolution(id=uuid4(), engineering=True),
            uuid4(),
            GUARD,
            Task.SCREEN,
            "fixture",
            496,
            16,
        )
    ledger.reserve(eng, uuid4(), SECONDARY, Task.VERIFY, "fixture", 2500, 512)


def test_old_campaign_absolute_stop_counts_all_attempts_and_survives_restart(tmp_path):
    ledger = Ledger(repair_options(tmp_path, recovery_stop=3, repair_campaign="authorized_next"))
    earlier = Ledger(repair_options(tmp_path))
    earlier.reserve_catalog("test")
    run = Resolution(id=uuid4())
    for _ in range(2):
        ledger.reserve(run, uuid4(), GUARD, Task.SCREEN, "screened", 496, 16)
    for source in (ledger, earlier):
        with pytest.raises(Blocked, match="recovery_limit"):
            source.reserve(run, uuid4(), GUARD, Task.SCREEN, "screened", 496, 16)
    with ledger.snapshot() as db:
        assert tuple(db.execute("SELECT requests,tokens FROM campaign_policy").fetchone()) == (
            80,
            250000,
        )
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 2


def test_focused_controls_never_admit_blocked_engineering(tmp_path):
    from resolveos.agent.routing import PRIMARY

    opts = repair_options(tmp_path, protect_repair=True, quotas={PRIMARY: (30, 1000, 8000, 25000)})
    ledger = Ledger(opts)
    with ledger.transaction():
        pass
    with pytest.raises(Blocked, match="daily_exhausted"):
        ledger.preflight()
    before = opts.ledger.read_bytes()
    assert ledger.review_preflight(RECOVERY)["requests"] == 74
    assert opts.ledger.read_bytes() == before
    with pytest.raises(Blocked, match="daily_exhausted"):
        ledger.preflight(readonly=True)
    for model in (GUARD, SECONDARY):
        blocked = Ledger(
            repair_options(tmp_path, protect_repair=True, quotas={model: (30, 1000, 15000, 2000)})
        )
        with pytest.raises(Blocked, match="daily_exhausted"):
            blocked.review_preflight(RECOVERY)
    tight = Ledger(repair_options(tmp_path, protect_repair=True, campaign_calls=69))
    with pytest.raises(Blocked, match="campaign_allocation"):
        tight.review_preflight(RECOVERY)


async def test_scoped_review_prefers_object_without_trusting_it(tmp_path, monkeypatch):
    options = repair_options(tmp_path, recovery_stop=47, repair_campaign="followup")
    session = Session(SecretStr("test"), options, Resolution(id=uuid4()), uuid4())

    async def exchange(key, body, seconds):
        assert body["model"] == SECONDARY and body["response_format"] == {"type": "json_object"}
        return ok(SECONDARY, json.dumps(GOOD | {"contradictions": ["wrong count"]}))

    monkeypatch.setattr(groq, "exchange", exchange)
    source = uuid4()
    with pytest.raises(Failure, match="verification_disagreement"):
        await verify(session, "primary", proposal(source), {str(source): {"units": 2}})
    assert len(session.events) == 1 and not session.checks.get("verified_by")


async def test_recovery_selection_rejects_out_of_phase_classification(tmp_path, monkeypatch):
    from resolveos.agent.orchestration import MultiModel
    from tests.agent.test_orchestration import decision, request

    org = uuid4()
    provider = MultiModel(config(tmp_path, org, retries=0), org)
    req = request("We are seeing incorrect results", source=str(uuid4()))
    data = json.loads(req.inputs)
    u = data["untrusted"]
    u["rechecked"] = [u["recent"][0]["id"]]
    u["human"] = [dict(status="ANSWER", response="Daily", question="Period?")]
    seen = []

    async def exchange(key, body, seconds):
        if body["model"] == GUARD:
            return ok(GUARD, "0.01")
        actions = body["response_format"]["json_schema"]["schema"]["properties"]["action"]["anyOf"]
        seen.extend(k for b in actions for k in b["properties"]["kind"]["enum"])
        bad = decision(
            "CLASSIFY",
            label="BUG",
            certainty="PROVISIONAL",
            alternative="UNKNOWN",
            missing="scope",
            disposition="INVESTIGATE",
            contradicts=[],
        )
        return ok(body["model"], json.dumps(bad))

    monkeypatch.setattr(groq, "exchange", exchange)
    result = await provider.generate(req.model_copy(update={"inputs": json.dumps(data)}))
    assert set(seen) == {"CALL_TOOL", "ASK_USER", "ESCALATE"}
    assert result.error == "invalid_decision" and result.text is None


def test_routine_recheck_does_not_take_over_diagnosis():
    u = {
        "recent": [{"id": "previous", "status": "SUCCEEDED"}],
        "rechecked": ["previous"],
        "human": [{"status": "ANSWER", "response": "Daily"}],
    }
    assert select({"untrusted": u})[0] == Task.SELECT
    u["recent"].append(
        {"status": "SUCCEEDED", "decision": {"action": {"kind": "CALL_TOOL", "tool": "archive"}}}
    )
    assert select({"untrusted": u})[0] == Task.CLASSIFY
    u["recent"][-1]["status"] = "FAILED"
    assert select({"untrusted": u})[0] == Task.REASON
    u["recent"][-1] = {"status": "SUCCEEDED", "decision": {"action": {"kind": "CLASSIFY"}}}
    u["classification"] = {"committed": True}
    assert select({"untrusted": u})[0] == Task.SUMMARY


def test_clarify_then_select_then_reason():
    u = {"objective": "My daily report looks incorrect"}
    assert select({"untrusted": u})[0] == Task.CLARIFY
    u["human"] = [{"status": "ANSWER", "response": "Daily figures for all staff"}]
    assert select({"untrusted": u})[0] == Task.SELECT
    u["recent"] = [{"status": "SUCCEEDED", "decision": {"action": {"kind": "CALL_TOOL"}}}]
    assert select({"untrusted": u})[0] == Task.REASON
