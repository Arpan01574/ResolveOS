"""Receipt and selection boundaries for failed post-clarification decisions."""

import json
from uuid import uuid4

import pytest

from evaluation_fixtures.agent.fixture import ask, call
from resolveos.agent.contracts import Decision
from resolveos.agent.gateway import validate
from resolveos.agent.intake import report_wait
from resolveos.agent.models import Action
from resolveos.agent.orchestration import MultiModel, empty_report
from resolveos.agent.prompt import REPORT_DATES, SYSTEM
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.recovery import (
    capacity_authorized,
    pending_report,
    rejected_selection,
    stopped_clarification,
)
from resolveos.agent.routing import GUARD, PRIMARY, ROUTINE, Task
from resolveos.agent.service import now
from resolveos.agent.tools import ReportFilters
from resolveos.core.errors import Failure
from resolveos.memory.contracts import digest
from tests.agent.test_closure import repair_options
from tests.agent.test_evidence_followup import linked
from tests.agent.test_orchestration import config, stub


def failed(reason="invalid_decision"):
    event = dict(
        task=Task.CLARIFY,
        model=ROUTINE,
        response_format="json_schema",
        attempt=0,
        status=200 if reason == "invalid_decision" else 400,
        outcome=reason,
    )
    checks = dict(
        guard="passed",
        guard_backend="local",
        independent_review_invoked=False,
        phase="clarification",
        sent=True,
        provider_dispatched=True,
        attempted=1,
        schema_errors=["summary/string_too_long"],
        provider_outcome=reason,
    )
    return Action(
        status="FAILED",
        finished=now(),
        observation={"error": reason},
        usage=dict(checks=checks, invocations=[event]),
    )


@pytest.mark.parametrize("field", ["summary", "action.expected"])
def test_length_correction_cannot_retry_a_verdict(field):
    step = failed()
    checks = step.usage["checks"]
    checks["schema_errors"] = [field + "/string_too_long"]
    rows = [Action(), step]
    assert stopped_clarification(rows, "invalid_decision")
    for change in (
        dict(guard="quarantined"),
        dict(independent_review_invoked=True),
        dict(schema_errors=["action.arguments/invalid"]),
        dict(phase="safety"),
    ):
        step.usage["checks"] = checks | change
        assert not stopped_clarification(rows, "invalid_decision")
    step.usage["checks"] = checks
    step.decision = ask()
    assert not stopped_clarification(rows, "invalid_decision")


def test_format_correction_stops_at_one_rejected_schema_and_never_retries_a_verdict():
    row = failed("json_validate_failed")
    row.id, row.run_id = uuid4(), uuid4()
    checks = row.usage["checks"]
    checks.update(phase="answered_clarification", validation_phase="provider")
    attempt = row.usage["invocations"][0]
    attempt.update(task=Task.SELECT, resolution=str(row.run_id), correlation=str(row.id))
    assert rejected_selection([row])
    assert not rejected_selection([row, row])
    for change in [
        dict(attempt=1),
        dict(task=Task.SAFETY),
        dict(status=429),
        dict(correlation=str(uuid4())),
        dict(response_format="json_object"),
    ]:
        row.usage["invocations"] = [attempt | change]
        assert not rejected_selection([row])
    row.usage["invocations"] = [attempt]
    for change in [
        dict(guard="quarantined"),
        dict(independent_review_invoked=True),
        dict(phase="prior_failure"),
        dict(safety_allow=False),
    ]:
        row.usage["checks"] = checks | change
        assert not rejected_selection([row])
    row.usage["checks"] = checks
    row.decision = ask()
    assert not rejected_selection([row])


def test_provider_rejection_and_local_repeat_stop_are_distinct():
    end = failed("json_validate_failed")
    assert stopped_clarification([Action(), end], "json_validate_failed")
    end.usage["invocations"][0]["status"] = 429
    assert not stopped_clarification([Action(), end], "json_validate_failed")
    prior = Action(status="REJECTED", decision=ask(), observation={"error": "redundant_question"})
    end.observation["error"] = "prior_failed_step"
    end.usage["checks"].update(phase="prior_failure", attempted=0, provider_dispatched=False)
    assert not stopped_clarification([prior, end], "prior_failed_step")
    end.usage["invocations"] = []
    assert stopped_clarification([prior, end], "prior_failed_step")
    prior.observation["error"] = "safety_denied"
    assert not stopped_clarification([prior, end], "prior_failed_step")


def test_reconciliation_counts_unknown_sends_on_previously_empty_steps(tmp_path):
    ledger = Ledger(repair_options(tmp_path))
    rid, action, pending = uuid4(), uuid4(), uuid4()
    event = dict(
        id=str(uuid4()),
        resolution=str(rid),
        correlation=str(action),
        model=ROUTINE,
        task=Task.CLARIFY,
        status=400,
        outcome="json_validate_failed",
        attempt=0,
    )
    statement = """INSERT INTO calls (id,campaign,resolution,correlation,model,task,status,outcome,
        attempt,created,tokens,reserved_input,reserved_output) VALUES
        (:id,'isolated',:resolution,:correlation,:model,:task,:status,:outcome,:attempt,1,10,8,2)"""
    with ledger.transaction() as db:
        db.execute(statement, event)
    journal = {action: [event], pending: []}
    ledger.check_journal(rid, journal)
    with pytest.raises(Blocked, match="reconciliation_required"):
        ledger.check_journal(rid, {action: [event | dict(status=200)]})
    with ledger.transaction() as db:
        db.execute(
            statement, event | dict(id=str(uuid4()), correlation=str(pending), outcome="reserved")
        )
    with pytest.raises(Blocked, match="reconciliation_required"):
        ledger.check_journal(rid, journal)


@pytest.mark.parametrize("choice", ["conversation", "issue"])
async def test_rechecked_conversation_is_visible_but_cannot_be_selected_again(
    tmp_path, monkeypatch, choice
):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, ids = linked("conversation")
    data = json.loads(req.inputs)
    data["untrusted"].update(
        answered_history=True, human=[dict(status="ANSWER", question="Where?", response="Unknown.")]
    )
    req = req.model_copy(update=dict(inputs=json.dumps(data)))

    def choose(model, text):
        if model == GUARD:
            return "0"
        assert model == ROUTINE
        payload = json.loads(text)
        assert payload["untrusted"]["human"] == data["untrusted"]["human"]
        assert payload["untrusted"]["recent"][0]["id"] == ids[0]
        assert all(t["name"] != "conversation" for t in payload["tools"])
        assert "conversation" not in payload.get("available_reads", {})
        return call(choice)

    stub(monkeypatch, choose)
    result = await provider.generate(req)
    if choice == "conversation":
        assert result.error == "permission_denied"
    else:
        assert validate(result).action.tool == "issue"


def test_report_prompt_and_explicit_bounds_match_crm():
    from sample_crm.collection_crm.analytics import Window

    assert REPORT_DATES in SYSTEM.split("Start by gathering")[0]
    for start, end, valid in [
        ("2024-02-29", "2024-03-01", True),
        ("2024-02-29", "2024-02-29", False),
        ("2024-03-01", "2024-02-29", False),
        ("2024-01-01", "2025-01-01", True),
        ("2024-01-01", "2025-01-02", False),
        ("1999-12-31", "2000-01-01", False),
        ("2100-01-01", "2100-01-02", False),
    ]:
        for schema in (ReportFilters, Window):
            if valid:
                assert schema.model_validate(dict(start=start, end=end)).start
            else:
                with pytest.raises(ValueError):
                    schema.model_validate(dict(start=start, end=end))


def invalid_window():
    return dict(
        id=str(uuid4()),
        status="FAILED",
        decision=call("dashboard", start="2024-12-31", end="2024-12-31"),
        observation={"error": "invalid_arguments"},
    )


def test_no_report_repair_on_denial_ambiguous_payload_or_other_tool():
    last = invalid_window()
    assert empty_report(last)
    assert not empty_report(last | dict(observation={"error": "safety_denied"}))
    assert not empty_report(last | dict(status="SUCCEEDED"))
    last["decision"]["action"]["tool"] = "issue"
    assert not empty_report(last)
    last = invalid_window()
    last["decision"]["action"]["arguments"] = (
        '{"start":"2024-12-31","end":"2024-12-31","end":"2024-12-31"}'
    )
    assert not empty_report(last)


def test_renewed_capacity_is_bound_to_the_proposal_before_execution():
    target = uuid4()
    current = Action(id=target, status="RESERVED")
    assert capacity_authorized(str(target), dict(action=str(target)), [current])
    assert not capacity_authorized(str(target), {}, [current])
    current.status = "PROPOSED"
    current.decision = call("dashboard", start="2024-12-31", end="2025-01-01")
    assert capacity_authorized(str(target), {}, [current])
    assert not capacity_authorized(str(uuid4()), {}, [current])
    assert not capacity_authorized(str(target), {}, [current, Action()])
    current.status = "SUCCEEDED"
    assert capacity_authorized(str(target), {}, [current, Action()])
    assert not capacity_authorized(str(target), dict(action=str(uuid4())), [current])
    current.status = "REJECTED"
    assert not capacity_authorized(str(target), {}, [current])


def test_reuse_requires_exact_validated_decision_before_tool_authorization():
    first = Action(**(invalid_window() | dict(id=uuid4())))
    proposed = Action(
        decision=call("dashboard", start="2024-12-31", end="2025-01-01"),
        status="REJECTED",
        observation=dict(error="stale_recovery"),
    )
    for row, phase in [(first, "answered_clarification"), (proposed, "report_window")]:
        row.usage = dict(
            invocations=[dict(task=Task.SELECT, model=ROUTINE, status=200, outcome="validated")],
            checks=dict(
                phase=phase,
                guard="passed",
                validation_phase="validated",
                guard_backend="local",
                digest=digest(Decision.model_validate(row.decision).model_dump_json()),
            ),
        )
    rows = [first, proposed]
    assert pending_report(rows) is proposed
    proposed.fingerprint = "already attempted"
    with pytest.raises(Failure):
        pending_report(rows)
    proposed.fingerprint = None
    proposed.observation["error"] = "safety_denied"
    with pytest.raises(Failure):
        pending_report(rows)
    proposed.observation["error"] = "stale_recovery"
    proposed.decision["action"]["expected"] = "tampered"
    with pytest.raises(Failure):
        pending_report(rows)


def test_only_unsent_local_reasoning_wait_can_change_route():
    first = Action(
        **(invalid_window() | dict(id=uuid4())),
        usage=dict(checks=dict(phase="answered_clarification", guard="passed")),
    )
    checks = dict(
        guard="passed",
        guard_backend="local",
        sent=False,
        attempted=0,
        provider_dispatched=False,
        independent_review_invoked=False,
        pending_task="reasoning",
        pending_model=PRIMARY,
        pending_route="prior_failure",
        local_refusal="daily_exhausted",
    )
    pending = Action(
        id=uuid4(), step=2, status="RESERVED", usage=dict(invocations=[], checks=checks)
    )
    wait = dict(
        step=2,
        action=str(pending.id),
        role="reasoning",
        reason="daily_exhausted",
        phase="prior_failure",
        model=PRIMARY,
    )
    rows = [first, pending]
    assert report_wait(rows, wait)
    assert not report_wait(rows, wait | dict(action=str(uuid4())))
    assert not report_wait([first, *rows], wait)
    for change in [
        dict(guard="denied"),
        dict(sent=True),
        dict(attempted=1),
        dict(provider_dispatched=True),
        dict(independent_review_invoked=True),
        dict(pending_task="safety"),
    ]:
        pending.usage["checks"] = checks | change
        assert not report_wait(rows, wait)
    pending.usage["checks"] = checks | dict(local_refusal="provider_limit")
    assert not report_wait(rows, wait | dict(reason="provider_limit"))
    pending.usage["checks"] = checks
    pending.usage["invocations"] = [dict(status=429)]
    assert not report_wait(rows, wait)


@pytest.mark.parametrize(
    "changes,error",
    [
        ({}, None),
        ({"end": "2025-01-02"}, "invalid_arguments"),
        ({"start": "2024-12-30", "end": "2024-12-31"}, "invalid_arguments"),
        ({"agent_id": str(uuid4())}, "invalid_arguments"),
        ({"tool": "audit"}, "permission_denied"),
    ],
)
async def test_correction_only_allows_original_read_for_one_day(
    tmp_path, monkeypatch, changes, error
):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, _ = linked()
    data = json.loads(req.inputs)
    data["tools"].extend(
        {"name": tool, "parameters": "ReportFilters"} for tool in ("dashboard", "audit")
    )
    data["schemas"]["ReportFilters"] = ReportFilters.model_json_schema()
    data["untrusted"].update(answered_history=True, recent=[invalid_window()])
    req = req.model_copy(update=dict(inputs=json.dumps(data)))

    def choose(model, text):
        if model == GUARD:
            return "0"
        assert model == ROUTINE
        payload = json.loads(text)
        assert [t["name"] for t in payload["tools"]] == ["dashboard"]
        assert payload["untrusted"]["recent"][0]["observation"]["error"] == "invalid_arguments"
        args = dict(tool="dashboard", start="2024-12-31", end="2025-01-01") | changes
        return call(args.pop("tool"), **args)

    stub(monkeypatch, choose)
    result = await provider.generate(req)
    if error:
        assert result.error == error
    else:
        assert validate(result).action.tool == "dashboard"
