"""An expired worker lease and an unsent action are separate prerequisites."""

from datetime import timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from resolveos.agent.contracts import Spend
from resolveos.agent.models import Action, Run
from resolveos.agent.planner import format_correction
from resolveos.agent.routing import Task, select
from resolveos.agent.service import capacity_window_open, now
from resolveos.agent.unsent import expired, initial_wait, rejected_intake, synthesis_reads
from resolveos.flow.contracts import Settings


def deferred() -> tuple[Run, Action]:
    action = Action(
        id=uuid4(),
        step=2,
        status="RESERVED",
        decision=None,
        usage={
            "invocations": [],
            "checks": {
                "sent": False,
                "guard": "passed",
                "provider_dispatched": False,
                "independent_review_invoked": False,
                "attempted": 0,
            },
        },
    )
    marker = dict(
        action=str(action.id), step=2, campaign="demo", reason="daily_exhausted", defer_seconds=60
    )
    run = Run(
        status="RUNNING",
        waiting_since=now() - timedelta(minutes=20),
        conclusion={"capacity_wait": marker},
    )
    return run, action


def test_a_new_scope_does_not_reopen_the_old_start_window() -> None:
    run, action = deferred()
    wait = run.conclusion["capacity_wait"]
    assert not capacity_window_open(run, wait)
    assert expired(run, action, "demo", retired=False)
    assert not expired(run, action, "other", retired=False)
    assert not expired(run, action, "demo", retired=True)
    run.status = action.status = "CANCELLED"
    assert not expired(run, action, "demo", retired=True)
    run.conclusion["reason"] = "expired_unsent_step"
    assert expired(run, action, "demo", retired=True)
    assert not expired(run, action, "demo", retired=False)
    assert not capacity_window_open(run, wait)


def test_only_a_bound_transport_rejection_keeps_the_original_route() -> None:
    failed = {"status": "REJECTED", "observation": {"error": "format_retry"}, "decision": None}
    data = {"untrusted": {"objective": "The printed export has missing labels", "recent": [failed]}}
    assert select(data) == (Task.REASON, "prior_failure")
    assert select(data, format_retry=True) == (Task.CLASSIFY, "routine_intake")
    assert data["untrusted"]["recent"] == [failed]
    failed["observation"] = {"error": "safety_denied"}
    assert select(data, format_retry=True) == (Task.REASON, "prior_failure")


def test_expired_format_retry_keeps_the_charge_and_requires_an_unsent_second_step() -> None:
    parent, pending = deferred()
    parent.id = pending.run_id = uuid4()
    parent.actor_id = pending.actor_id = uuid4()
    parent.spend = {"calls": 1, "retries": 1, "tools": 0}
    pending.usage["checks"].update(guard_backend="local", local_refusal="daily_exhausted")
    first = Action(
        id=uuid4(),
        run_id=parent.id,
        actor_id=parent.actor_id,
        step=1,
        status="REJECTED",
        finished=now(),
        observation={"error": "format_retry"},
    )
    call = dict(
        id=str(uuid4()),
        task=Task.CLASSIFY,
        response_format="json_schema",
        status=400,
        outcome="json_validate_failed",
        correlation=str(first.id),
        resolution=str(parent.id),
        attempt=0,
    )
    first.usage = dict(
        invocations=[call],
        checks=dict(
            guard="passed",
            guard_backend="local",
            independent_review_invoked=False,
            attempted=1,
            sent=False,
            local_refusal="minute_exhausted",
            pending_task=Task.CLASSIFY,
        ),
    )
    rows = [first, pending]
    assert rejected_intake(parent, rows, "demo", retired=False)
    assert not initial_wait(parent, rows, "demo", retired=False)
    for key, value in dict(
        status=429,
        attempt=1,
        outcome="denied",
        task=Task.SAFETY,
        correlation=str(uuid4()),
        response_format="json_object",
    ).items():
        first.usage["invocations"] = [call | {key: value}]
        assert not rejected_intake(parent, rows, "demo", retired=False)
    first.usage["invocations"] = [call, call]
    assert not rejected_intake(parent, rows, "demo", retired=False)
    first.usage["invocations"] = [call]
    pending.usage["checks"]["sent"] = True
    assert not rejected_intake(parent, rows, "demo", retired=False)


@pytest.mark.parametrize(
    "key,value",
    [
        ("guard", "denied"),
        ("sent", True),
        ("provider_dispatched", True),
        ("independent_review_invoked", True),
        ("attempted", 1),
    ],
)
def test_missing_or_adverse_receipts_are_ineligible(key: str, value: object) -> None:
    run, action = deferred()
    checks = action.usage["checks"]
    del checks[key]
    assert not expired(run, action, "demo", retired=False)
    checks[key] = value
    assert not expired(run, action, "demo", retired=False)


def test_reject_a_live_window_different_step_or_attempted_call() -> None:
    run, action = deferred()
    run.waiting_since = now()
    assert not expired(run, action, "demo", retired=False)
    run, action = deferred()
    action.step += 1
    assert not expired(run, action, "demo", retired=False)
    run, action = deferred()
    action.usage["invocations"] = [{"status": 400}]
    assert not expired(run, action, "demo", retired=False)
    run, action = deferred()
    action.decision = {"kind": "ESCALATE"}
    assert not expired(run, action, "demo", retired=False)


def test_unsent_selection_requires_a_run_and_a_campaign() -> None:
    with pytest.raises(ValidationError):
        Settings(unsent_action=uuid4(), continuation_run=None)
    with pytest.raises(ValidationError):
        Settings(unsent_action=uuid4(), continuation_run=uuid4(), resume=True, campaign=None)


def test_first_reservation_requires_an_expired_and_entirely_unused_run() -> None:
    run, step = deferred()
    run.id = step.run_id = uuid4()
    run.actor_id = step.actor_id = uuid4()
    run.spend = Spend().model_dump(mode="json")
    run.conclusion["capacity_wait"]["step"] = step.step = 1
    step.usage["checks"].update(guard_backend="local", local_refusal="daily_exhausted")
    assert initial_wait(run, [step], "demo", retired=False)
    assert not initial_wait(run, [step, step], "demo", retired=False)
    assert not initial_wait(run, [step], "other", retired=False)
    assert not initial_wait(run, [step], "demo", retired=True)
    run.spend["calls"] = 1
    assert not initial_wait(run, [step], "demo", retired=False)
    run.spend["calls"] = 0
    step.actor_id = uuid4()
    assert not initial_wait(run, [step], "demo", retired=False)
    step.actor_id = run.actor_id
    step.usage["checks"]["guard"] = "quarantined"
    assert not initial_wait(run, [step], "demo", retired=False)


def test_only_the_failed_format_checkpoint_preserves_object_mode() -> None:
    previous = Action(step=1, status="REJECTED", observation={"error": "format_retry"})
    assert format_correction([previous])
    assert not format_correction([])
    assert not format_correction([previous, Action(step=2, status="SUCCEEDED")])
    previous.observation = {"error": "safety_denial"}
    assert not format_correction([previous])


def test_synthesis_requires_complete_scoped_reads_and_an_unsent_decision() -> None:
    run = Run(
        id=uuid4(),
        actor_id=uuid4(),
        status="BUDGET_EXHAUSTED",
        conclusion={"reason": "request_too_large"},
        disposition={},
    )
    scope = dict(run_id=run.id, actor_id=run.actor_id, memory_version=6, source_version=4)
    read = Action(
        **scope,
        step=1,
        decision={"action": {"kind": "CALL_TOOL", "tool": "dashboard"}},
        finished=now(),
        status="SUCCEEDED",
        observation={"truncated": False, "data": {"count": 0}},
    )
    _, stopped = deferred()
    for name, value in scope.items():
        setattr(stopped, name, value)
    stopped.status = "FAILED"
    stopped.usage["error"] = "request_too_large"
    checks = stopped.usage["checks"]
    checks.update(phase="synthesize_observation", local_refusal="request_too_large")
    rows = [read, stopped]
    assert synthesis_reads(run, rows)
    for field, value in (
        ("memory_version", 5),
        ("source_version", 3),
        ("run_id", uuid4()),
        ("actor_id", uuid4()),
        ("step", 4),
        ("status", "REJECTED"),
        ("observation", {"truncated": True, "data": {}}),
        ("decision", {"action": {"kind": "CALL_TOOL", "tool": "product_edit"}}),
    ):
        previous = getattr(read, field)
        setattr(read, field, value)
        assert not synthesis_reads(run, rows)
        setattr(read, field, previous)
    for name, changed in (("sent", True), ("guard", "denied"), ("phase", "prior_failure")):
        original = checks[name]
        checks[name] = changed
        assert not synthesis_reads(run, rows)
        checks[name] = original
    assert synthesis_reads(run, rows)
    stopped.usage["invocations"] = [{"status": 400}]
    assert not synthesis_reads(run, rows)
