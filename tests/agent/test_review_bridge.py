import json
from uuid import UUID, uuid4, uuid5

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from evaluation_fixtures.agent.reviewer import INTAKE, RECOVERY, check
from resolveos.agent import groq
from resolveos.agent.contracts import Decision, Finish
from resolveos.agent.dispatch import Session
from resolveos.agent.quota import Blocked, DailyExhausted, Ledger
from resolveos.agent.routing import GUARD, PRIMARY, ROUTINE, SECONDARY, Resolution, Task, select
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


def test_daily_retry_checks_both_campaigns_without_debits(tmp_path, monkeypatch):
    from time import time

    org = uuid4()
    opts = repair_options(tmp_path, campaign="initial", recovery_stop=30, repair_campaign="repair")
    initial = Ledger(opts)
    repair = Ledger(repair_options(tmp_path, campaign="repair", protect_repair=True))
    check_run = Resolution(id=uuid5(org, "repair/independent-evidence-check"))
    for model, task, outcome in [
        (GUARD, Task.SCREEN, "validated"),
        (SECONDARY, Task.VERIFY, "validated"),
        (SECONDARY, Task.VERIFY, "verification_disagreement"),
    ]:
        ticket = repair.reserve(check_run, uuid4(), model, task, "control", 100, 10)
        repair.finish(ticket, outcome, 200, 1.0, {})
    interrupted = Resolution(id=uuid4())
    for _ in range(6):
        ticket = initial.reserve(interrupted, uuid4(), GUARD, Task.SCREEN, "screen", 100, 10)
        initial.finish(ticket, "validated", 200, 1.0, {})
    ticket = initial.reserve(
        interrupted, uuid4(), ROUTINE, Task.SELECT, "rechecked_lookup", 500, 80
    )
    initial.finish(ticket, "ambiguous_classification", 200, 1.0, {})
    now = time() + 61
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: now)
    before = opts.ledger.read_bytes()
    assert initial.recovery_preflight(org, interrupted.id)["requests"] == 66 + 23
    with pytest.raises(Blocked, match="review_check_required"):
        initial.recovery_preflight(uuid4(), interrupted.id)
    with pytest.raises(Blocked, match="recovery_receipt"):
        initial.recovery_preflight(org, uuid4())
    with pytest.raises(Blocked, match="recovery_limit"):
        Ledger(opts.model_copy(update={"recovery_stop": 29})).recovery_preflight(
            org, interrupted.id
        )
    assert opts.ledger.read_bytes() == before
    with initial.transaction() as db:
        db.execute(
            "INSERT INTO prior(reference,model,expires,requests,tokens) VALUES(?,?,?,?,?)",
            ("shared", PRIMARY, now + 120, 1, opts.quota(PRIMARY)[3] - 40000),
        )
    before = opts.ledger.read_bytes()
    assert repair.preflight(readonly=True)["requests"] == 66
    with pytest.raises(DailyExhausted) as blocked:
        initial.recovery_preflight(org, interrupted.id)
    assert blocked.value.models[PRIMARY].units_needed == 64000
    assert opts.ledger.read_bytes() == before
    with initial.transaction() as db:
        db.execute("UPDATE calls SET route='unrelated' WHERE id=?", (ticket.id,))
    with pytest.raises(Blocked, match="recovery_receipt"):
        initial.recovery_preflight(org, interrupted.id)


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


def recovery_lookup_request():
    from resolveos.agent.tools import Search
    from tests.agent.test_orchestration import request

    req = request("We are seeing incorrect results", source=str(uuid4()))
    data = json.loads(req.inputs)
    # The issue read was revalidated. Offer a distinct read for the missing definition.
    data["tools"].append({"name": "archive", "parameters": "Search"})
    data["schemas"]["Search"] = Search.model_json_schema()
    u = data["untrusted"]
    u["rechecked"] = [u["recent"][0]["id"]]
    u["human"] = [dict(status="ANSWER", response="Daily", question="Period?")]
    return req.model_copy(update={"inputs": json.dumps(data)})


async def test_recovery_selection_rejects_out_of_phase_classification(tmp_path, monkeypatch):
    from resolveos.agent.orchestration import MultiModel
    from tests.agent.test_orchestration import decision

    org = uuid4()
    provider = MultiModel(config(tmp_path, org, retries=0), org)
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
    result = await provider.generate(recovery_lookup_request())
    assert set(seen) == {"CALL_TOOL", "ASK_USER", "ESCALATE"}
    assert result.error == "invalid_decision" and result.text is None


async def test_recovery_lookup_can_gather_evidence_without_classifying(tmp_path, monkeypatch):
    from resolveos.agent.orchestration import MultiModel
    from tests.agent.test_orchestration import call

    org = uuid4()
    provider = MultiModel(config(tmp_path, org, retries=0), org)
    lookup = call("archive", query="Daily reporting definition", policy=True, mode="auto")
    models = stub(monkeypatch, lambda model, _: "0.01" if model == GUARD else lookup)
    result = await provider.generate(recovery_lookup_request())
    assert result.error is None and result.text
    assert json.loads(result.text)["action"]["kind"] == "CALL_TOOL"
    assert json.loads(result.text)["action"]["tool"] == "archive"
    assert [m for m in models if m != GUARD] == [ROUTINE]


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


def test_rejected_transport_needs_fresh_screening_and_signed_scope(tmp_path, monkeypatch):
    from time import time

    from resolveos.agent.routing import SAFETY

    org = uuid4()
    opts = repair_options(tmp_path, campaign="first", recovery_stop=40, repair_campaign="separate")
    check_run = Resolution(id=uuid5(org, "separate/independent-evidence-check"))
    initial = Ledger(opts)
    repair = Ledger(repair_options(tmp_path, campaign="separate", protect_repair=True))
    guard = repair.reserve(check_run, uuid4(), GUARD, Task.SCREEN, "control", 100, 10)
    repair.finish(guard, "validated", 200, 1.0, {})
    for outcome in ("validated", "verification_disagreement"):
        ticket = repair.reserve(check_run, uuid4(), SECONDARY, Task.VERIFY, "control", 110, 20)
        repair.finish(ticket, outcome, 200, 1.0, {})
    r = Resolution(id=uuid4())
    for model, task, route in [
        (GUARD, Task.SCREEN, "objective"),
        (ROUTINE, Task.SELECT, "rechecked_lookup"),
        (SAFETY, Task.SAFETY, "high_impact"),
        (PRIMARY, Task.REASON, "synthesize_observation"),
    ]:
        ticket = initial.reserve(r, uuid4(), model, task, route, 150, 100)
        error = model == PRIMARY
        initial.finish(
            ticket, "json_validate_failed" if error else "validated", 400 if error else 200, 1.0, {}
        )
    with pytest.raises(Blocked, match="minute_exhausted"):
        initial.recovery_preflight(org, r.id, transport=True)
    later = time() + 61
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: later)
    before = opts.ledger.read_bytes()
    assert initial.recovery_preflight(org, r.id, transport=True)["requests"] == 66 + 30
    with pytest.raises(Blocked, match="recovery_receipt"):
        initial.recovery_preflight(org, r.id)
    assert before == opts.ledger.read_bytes()
    with initial.transaction() as db:
        db.execute("UPDATE calls SET outcome='verification_disagreement' WHERE id=?", (ticket.id,))
    with pytest.raises(Blocked, match="recovery_receipt"):
        initial.recovery_preflight(org, r.id, transport=True)


async def test_transport_retry_does_not_consume_independent_reviewer(tmp_path, monkeypatch):
    opts = repair_options(tmp_path, campaign="first", recovery_stop=40, repair_campaign="separate")
    session = Session(SecretStr("offline"), opts, Resolution(id=uuid4()), uuid4())
    seen = []

    async def exchange(key, body, seconds):
        seen.append((body["model"], body["response_format"]["type"]))
        if len(seen) == 1:
            return httpx.Response(400, json={"error": {"code": "json_validate_failed"}})
        return ok(PRIMARY, '{"choice":"read"}')

    monkeypatch.setattr(groq, "exchange", exchange)
    model, result = await session.ask(
        Task.REASON,
        "synthesize_observation",
        "untrusted",
        "Select one JSON choice",
        {"type": "object"},
        100,
        json.loads,
    )
    assert seen == [(PRIMARY, "json_schema"), (PRIMARY, "json_object")]
    assert model == PRIMARY and result == {"choice": "read"}


async def test_campaign_read_timeout_requires_reconciliation(tmp_path, monkeypatch):
    s = Session(SecretStr("offline"), repair_options(tmp_path), Resolution(id=uuid4()), uuid4())

    async def lost(*args):
        raise httpx.ReadTimeout("no receipt")

    monkeypatch.setattr(groq, "exchange", lost)
    with pytest.raises(Failure, match="timeout"):
        await s.ask(Task.REASON, "test", "text", "system", {"type": "object"}, 32, str)
    assert len(s.events) == 1 and s.events[0]["outcome"] == "timeout"


def test_size_refusal_excludes_charged_slots_from_remaining_plan(tmp_path):
    from time import time

    org = uuid4()
    opts = repair_options(tmp_path, campaign="first", recovery_stop=30, repair_campaign="separate")
    initial = Ledger(opts)
    check_run = Resolution(id=uuid5(org, "separate/independent-evidence-check"))
    repair = Ledger(repair_options(tmp_path, campaign="separate", protect_repair=True))
    for model, task, outcome in [
        (GUARD, Task.SCREEN, "validated"),
        (SECONDARY, Task.VERIFY, "validated"),
        (SECONDARY, Task.VERIFY, "verification_disagreement"),
    ]:
        ticket = repair.reserve(check_run, uuid4(), model, task, "control", 110, 20)
        repair.finish(ticket, outcome, 200, 1.0, {})
    r = Resolution(id=uuid4())
    for model, task, route in [(GUARD, Task.SCREEN, "observation")] * 6 + [
        (ROUTINE, Task.SELECT, "rechecked_lookup"),
        (PRIMARY, Task.REASON, "prior_failure"),
    ]:
        ticket = initial.reserve(r, uuid4(), model, task, route, 150, 100)
        initial.finish(
            ticket,
            "json_validate_failed" if model == PRIMARY else "validated",
            400 if model == PRIMARY else 200,
            1.0,
            {},
        )
    with pytest.MonkeyPatch.context() as patch:
        future = time() + 61
        patch.setattr("resolveos.agent.quota.time", lambda: future)
        assert initial.recovery_preflight(org, r.id, transport=True)["requests"] == 66 + 22
