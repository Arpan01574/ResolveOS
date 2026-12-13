import pytest
from pydantic import ValidationError

from resolveos.agent.clarifications import repeats, settled, supplied_period
from resolveos.agent.gates import productivity_mismatch
from resolveos.agent.gateway import Config
from resolveos.agent.orchestration import compact
from resolveos.agent.routing import Task, output_limit
from resolveos.core.errors import Failure


def test_period_evidence_scope():
    q = "Which reporting period is affected?"
    assert repeats(q, "What date range should we compare?")
    assert supplied_period(q, "Reports disagree for April only")
    assert settled(q, "April", [])
    assert not settled(q, "April", ["March only"])
    assert not settled(q, "Not April", [])
    assert not settled(q, "unsure", [])
    for other in (
        "Which period for the east team?",
        "Which period for March?",
        "Which period is not affected?",
    ):
        assert not repeats(q, other)


def test_identified_trace_is_not_invalidated_by_absence_of_other_ids():
    q = "Can you provide the request ID or log identifiers?"
    answer = "Request ID: 9a07df7e-27cb-43bc-b29c-41c14a483187. No other log IDs."
    assert settled(q, answer, [])
    assert not settled(q, answer, ["Correction: changed reporting time"])
    assert not settled(q, "No other log IDs.", [])
    assert not settled(q, "Possibly " + answer, [])
    assert not settled("Which request ID and when?", answer, [])


def test_secondary_read_catalog():
    for title in (
        "Agents cannot reach customers after seven",
        "Agents cannot call customers after seven",
        "Agents can reach customers after eight",
    ):
        names = {"issue", "productivity", "eligibility", "logs", "policies"}
        d = compact(
            dict(
                untrusted=dict(objective=title, recent=[]),
                tools=[dict(name=n, parameters=n) for n in names],
                schemas={n: {} for n in names},
            )
        )
        assert set(d.get("available_reads", {})) | {v["name"] for v in d["tools"]} == names
        assert "repo_read" not in d["schemas"]


def test_recovery_preserves_observations_without_repeating_answered_prompt():
    from copy import deepcopy

    from resolveos.agent.screening import observations

    question = "Which office should be measured?"
    human = [{"question": question, "status": "ANSWER", "response": "All offices"}]
    hits = [
        dict(id=str(n), body=body, heading="Hours", trusted=False, truncated=False, active=True)
        for n, body in enumerate(("Weekdays", "Exception for holidays", "Disputed exception"))
    ]
    repeated = dict(
        id="duplicate",
        decision=dict(action=dict(kind="ASK_USER", key="office", question=question)),
        status="REJECTED",
        observation=dict(error="redundant_question"),
    )
    read = dict(
        id="reading",
        decision=dict(action=dict(kind="CALL_TOOL", tool="archive", arguments="{}")),
        status="SUCCEEDED",
        observation=dict(data={"hits": hits}),
    )
    data = dict(
        untrusted=dict(objective="Report history", human=human, recent=[repeated, read]),
        tools=[dict(name=n, parameters="Shared") for n in ("archive", "eligibility")],
        schemas={"Shared": {}},
    )
    request = compact(deepcopy(data))
    assert request["available_reads"] == {"eligibility": "Shared"}
    assert request["untrusted"]["human"] == human
    earlier = request["untrusted"]["recent"][0]
    assert earlier["decision"]["same_as"] == "human.question"
    assert earlier["observation"]["error"] == "redundant_question"
    packed = observations(request)["reading"]["data"]
    assert [
        packed["common"] | dict(zip(packed["columns"], row, strict=True)) for row in packed["hits"]
    ] == hits
    data["untrusted"]["recent"].reverse()
    assert "available_reads" not in compact(deepcopy(data))
    data["untrusted"]["recent"].reverse()
    repeated["observation"]["error"] = "permission_denied"
    assert "available_reads" not in compact(deepcopy(data))


def test_productivity_requires_counterexample():
    data = dict(scope={"team": "east"}, data=dict(attempted=12, connected=13, denied=0))
    assert productivity_mismatch(data)["maximum"] == 12
    data["data"]["connected"] = 10
    with pytest.raises(Failure, match="no_discrepancy"):
        productivity_mismatch(data)


def test_free_profile_roles():
    for provider, n in [("groq_free", 1200), ("groq_free", 900), ("openai", 1201)]:
        assert Config(_env_file=None, provider=provider, max_output_tokens=n).max_output_tokens == n
    with pytest.raises(ValidationError, match="free_output_limit_exceeded"):
        Config(_env_file=None, provider="groq_free", max_output_tokens=1201)
    assert [output_limit(t) for t in (Task.VERIFY, Task.SCREEN, Task.SAFETY)] == [512, 16, 320]


def test_scoped_objective_and_missing_coverage():
    from resolveos.agent.intake import repair_objective

    facts = dict(
        label="BUG",
        committed=True,
        evidence=["source"],
        comparison=dict(
            definition="approved",
            basis="SETTLED",
            scope=dict(start="2026-03-01", end="2026-04-01"),
            observed=[20, 3],
            expected=[15, 2],
        ),
    )
    spec = repair_objective("collection_dashboard", "Receipts differ", facts)
    assert "03-01" in spec.scope and "all agents" in spec.scope
    assert "SETTLED" in spec.expected and "20" in spec.observed
    with pytest.raises(Failure, match="verification_coverage_required"):
        repair_objective("collection_dashboard", "App search fails", facts | dict(comparison={}))


def test_revalidated_policy_projection_is_lossless():
    from resolveos.agent.routing import select

    hits = [
        dict(
            category="policy",
            body=body,
            heading="terms",
            parent="a",
            id=str(i),
            trusted=False,
            active=True,
        )
        for i, body in enumerate(("allowed", "exception", "conflicting scope"))
    ]
    data = dict(
        tools=[],
        schemas={},
        untrusted=dict(
            objective="dashboard",
            human=[dict(status="ANSWER", response="February")],
            rechecked=["a"],
            recent=[
                dict(
                    id="a",
                    status="SUCCEEDED",
                    decision=dict(action=dict(kind="CALL_TOOL", tool="archive")),
                    observation={"data": {"hits": hits}},
                )
            ],
        ),
    )
    result = compact(data)
    assert select(result) == (Task.REASON, "scoped_classification")
    packed = result["untrusted"]["recent"][0]["observation"]["data"]
    assert [
        packed["common"] | dict(zip(packed["columns"], row, strict=True)) for row in packed["hits"]
    ] == hits
