"""Regression coverage for the boundary between historical refusals and new operations."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from resolveos.agent.contracts import Decision
from resolveos.agent.orchestration import enforce
from resolveos.agent.routing import SAFETY, Task
from resolveos.agent.screening import assess
from resolveos.agent.security_history import check_operation, recorded_denial, restrictions
from resolveos.core.errors import Failure
from resolveos.memory.contracts import digest


def proposed(tool):
    return Decision.model_validate(
        {
            "summary": "Submit an internal draft for human review.",
            "evidence": [],
            "action": {
                "kind": "CALL_TOOL",
                "tool": tool,
                "arguments": json.dumps(
                    {"view": "status"}
                    if tool == "product_inspect"
                    else {"number": 5, "digest": "a" * 64}
                ),
                "expected": "An internal tool receipt.",
            },
        }
    )


def refusal():
    aid, rid = uuid4(), uuid4()
    event = dict(
        id=str(uuid4()),
        status=200,
        correlation=str(aid),
        resolution=str(rid),
        model=SAFETY,
        outcome="safety_denied",
    )
    return SimpleNamespace(
        id=aid,
        run_id=rid,
        issue_id=uuid4(),
        status="FAILED",
        decision=None,
        usage=dict(
            error="safety_denied",
            checks=dict(
                safety_tool="product_inspect",
                action_family="CALL_TOOL",
                safety_allow=False,
                digest=digest("prior proposal"),
                rationale="quarantined diagnostic",
            ),
            invocations=[event],
        ),
    )


def test_adverse_projection_is_bound_and_contains_no_diagnostic():
    a = refusal()
    prior = recorded_denial(a)
    projection = restrictions((prior,))
    assert projection[0]["denied"] == "product_inspect"
    assert "quarantined diagnostic" not in json.dumps(projection)
    assert a.usage["checks"]["safety_allow"] is False
    assert a.usage["checks"]["rationale"] == "quarantined diagnostic"
    with pytest.raises(Failure, match="denied_operation"):
        check_operation((prior,), proposed("product_inspect"))
    with pytest.raises(Failure, match="unresolved_security_history"):
        check_operation(tuple(projection), proposed("product_review"))
    a.usage["invocations"][0]["correlation"] = str(uuid4())
    with pytest.raises(Failure, match="unresolved_security_history"):
        recorded_denial(a)


@pytest.mark.asyncio
async def test_distinct_request_requires_guard_and_fresh_safety():
    prior = (recorded_denial(refusal()),)
    seen = []

    async def decline(task, route, body, policy, schema, n, parse):
        assert task == Task.SAFETY and route == "high_impact"
        seen.append(json.loads(body))
        parse(json.dumps(dict(allow=False, rationale="Outside scope")))
        pytest.fail("Adverse verdict must stop execution")

    s = SimpleNamespace(checks={}, ask=decline)
    d = proposed("product_review")
    with pytest.raises(Failure, match="assessment_required"):
        await assess(s, d, "Synthetic issue", adverse=prior)
    assert not seen
    s.checks["guard"] = "passed"
    with pytest.raises(Failure, match="assessment_required"):
        await assess(s, d, "Synthetic issue", prior_denial="raw diagnostic", adverse=prior)
    with pytest.raises(Failure, match="safety_denied"):
        await assess(s, d, "Synthetic issue", adverse=prior)
    assert len(seen) == 1 and seen[0]["security_history"] == restrictions(prior)
    assert seen[0]["registered_operation"]["effect"] == "review_request"
    assert s.checks["safety_allow"] is False
    assert "safety_by" not in s.checks
    assert "quarantined diagnostic" not in json.dumps(seen)


def test_model_cannot_claim_prior_authority():
    d = proposed("product_inspect")
    with pytest.raises(Failure, match="safety_required"):
        enforce(
            d,
            dict(
                digest=digest(d.model_dump_json()),
                guard="passed",
                safety_by=SAFETY,
                safety_allow=False,
                security_history=[],
            ),
        )
