"""Contract tests for missing observations and rejection telemetry. No live transport."""

import json
from uuid import uuid4

import pytest

from evaluation_fixtures.agent.fixture import ask, call, decision
from resolveos.agent.contracts import Decision
from resolveos.agent.dispatch import Session
from resolveos.agent.gateway import Reply, validate
from resolveos.agent.models import Action
from resolveos.agent.orchestration import MultiModel, intake_decision, intake_schema
from resolveos.agent.recovery import (
    declined_read,
    format_failure,
    operator_read_hold,
    unsent_size_failure,
)
from resolveos.agent.routing import GUARD, PRIMARY, ROUTINE, SAFETY, Resolution
from resolveos.agent.screening import assess, assessment_input
from resolveos.core.errors import Failure

from .test_orchestration import config, request, stub


def test_read_proposal_alias_is_strict_and_preserves_every_parameter():
    from resolveos.agent.groq import wire_schema
    from resolveos.agent.policy import restrict

    schema = wire_schema(request())
    restrict(schema, {"CALL_TOOL", "ASK_USER", "ESCALATE"})
    intake_schema(schema)
    assert "CALL_TOOL" not in json.dumps(schema)
    assert "CLASSIFY" not in json.dumps(schema)
    assert '"READ"' in json.dumps(schema)
    raw = call("archive", query="retention")
    expected = Decision.model_validate(raw)
    with pytest.raises(Failure):
        intake_decision(raw)
    obj = raw["action"]
    obj["kind"] = "READ"
    obj["source"] = obj["tool"]
    with pytest.raises(Failure):
        intake_decision(raw)
    del obj["tool"]
    assert validate(Reply(text=intake_decision(raw))) == expected
    assert validate(Reply(text=intake_decision(ask()))).action.kind == "ASK_USER"


def test_read_retry_excludes_denials_verdicts_and_already_corrected_proposals():
    from resolveos.agent.service import now

    step = Action(
        id=uuid4(),
        run_id=uuid4(),
        step=1,
        status="FAILED",
        finished=now(),
        observation={"error": "tool_use_failed"},
    )
    call_record = dict(
        id=str(uuid4()),
        resolution=str(step.run_id),
        correlation=str(step.id),
        model=ROUTINE,
        task="classification",
        response_format="json_object",
        attempt=0,
        outcome="tool_use_failed",
        status=400,
    )
    details = dict(
        guard="passed",
        guard_backend="local",
        provider_dispatched=True,
        sent=True,
        attempted=1,
        phase="routine_intake",
        validation_phase="provider",
        schema_revision="decision-v4",
        independent_review_invoked=False,
        provider_outcome="tool_use_failed",
    )
    step.usage = dict(checks=details, invocations=[call_record])
    assert declined_read(step)
    for key, value in dict(
        independent_review_invoked=True,
        guard="denied",
        schema_revision="intake-read-v1",
        validation_phase="safety",
    ).items():
        step.usage["checks"] = details | {key: value}
        assert not declined_read(step)
    step.usage["checks"] = details
    step.usage["invocations"] = [call_record | {"status": 200}]
    assert not declined_read(step)
    step.usage["invocations"] = [call_record, call_record]
    assert not declined_read(step)


@pytest.mark.parametrize("correction", [False, True])
async def test_first_read_keeps_the_registered_permission_boundary(
    tmp_path, monkeypatch, correction
):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org, guard_backend="local", campaign="intake"), org)
    req = request("The new export sheet lacks headings")
    data = json.loads(req.inputs)
    if correction:
        data["untrusted"]["recent"] = [
            dict(
                id=str(uuid4()),
                status="FAILED",
                decision=None,
                observation={"error": "tool_use_failed"},
            )
        ]
    req = req.model_copy(
        update={
            "inputs": json.dumps(data),
            "resolution": Resolution(id=uuid4(), intake_retry=correction),
        }
    )

    async def inspect_body(session, task, reason, text, guidance, schema, output, parse):
        assert reason == "routine_intake"
        assert session.checks["guard"] == "passed"
        choices = json.loads(text)["sources" if correction else "tools"]
        assert [x["name"] for x in choices] == ["issue"]
        assert "CLASSIFY" not in json.dumps(schema)
        proposal = call("issue")
        field = "source" if correction else "tool"
        if correction:
            proposal["action"]["kind"] = "READ"
            proposal["action"][field] = proposal["action"].pop("tool")
        proposal["action"][field] = "note"
        with pytest.raises(Failure, match="permission_denied"):
            parse(json.dumps(proposal))
        proposal["action"][field] = "issue"
        return ROUTINE, parse(json.dumps(proposal))

    async def screened(session, data):
        session.checks["guard"] = "passed"

    monkeypatch.setattr(provider.screen, "context", screened)
    monkeypatch.setattr(Session, "ask", inspect_body)
    result = await provider.generate(req)
    assert validate(result).action.tool == "issue"


def linked(*names):
    req = request("Investigate the service report")
    data = json.loads(req.inputs)
    data["tools"] = [
        {"name": n, "parameters": "At" if n == "eligibility" else "Empty"}
        for n in ("policies", "eligibility", "issue", "conversation", "note")
    ]
    data["schemas"]["At"] = {"required": ["at"]}
    ids = [str(uuid4()) for _ in names]
    data["untrusted"].update(
        rechecked=ids,
        recent=[
            dict(id=i, status="SUCCEEDED", decision=call(n), observation={"data": {"n": n}})
            for i, n in zip(ids, names, strict=True)
        ],
    )
    return req.model_copy(update={"inputs": json.dumps(data)}), ids


def test_only_a_rejected_read_envelope_permits_transport_correction():
    step = Action(id=uuid4(), run_id=uuid4(), status="FAILED")
    event = dict(
        resolution=str(step.run_id),
        correlation=str(step.id),
        task="tool_selection",
        response_format="json_schema",
        status=400,
        outcome="json_validate_failed",
    )
    checks = dict(
        phase="requester_observation",
        guard="passed",
        validation_phase="provider",
        provider_outcome="json_validate_failed",
        independent_review_invoked=False,
    )
    step.usage = dict(checks=checks, invocations=[event])
    assert format_failure(step)
    for change in [
        dict(status=200),
        dict(outcome="safety_denied"),
        dict(task="verification"),
        dict(correlation=str(uuid4())),
        dict(response_format="json_object"),
    ]:
        step.usage = dict(checks=checks, invocations=[event, event | change])
        assert not format_failure(step)
    step.usage = dict(checks=checks | {"safety_allow": False}, invocations=[event])
    assert not format_failure(step)


@pytest.mark.parametrize("correction", [False, True])
async def test_missing_requester_observation_is_a_read_before_classification(
    tmp_path, monkeypatch, correction
):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, _ = linked("productivity", "archive")
    req = req.model_copy(
        update={"resolution": req.resolution.model_copy(update={"format_retry": correction})}
    )

    def answer(model, text):
        if model == GUARD:
            return "0"
        assert model == ROUTINE
        data = json.loads(text)
        assert {t["name"] for t in data["tools"]} == {"issue", "conversation"}
        assert not data.get("available_reads")
        return call("conversation")

    stub(monkeypatch, answer)
    result = await provider.generate(req)
    assert result.checks["phase"] == "requester_observation"
    assert result.invocations[-1]["response_format"] == (
        "json_object" if correction else "json_schema"
    )
    assert validate(result).action.tool == "conversation"
    req, _ = linked("productivity", "archive", "conversation")
    stub(monkeypatch, lambda m, _: "0" if m == GUARD else call("issue"))
    assert (await provider.generate(req)).checks["phase"] == "scoped_classification"


async def test_escalated_requester_read_reconciles_answers_without_binding_a_solution(
    tmp_path, monkeypatch
):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, _ = linked("productivity", "archive")
    data = json.loads(req.inputs)
    data["untrusted"].update(
        prior_escalation="Which implementation should we build?",
        human=[{"status": "ANSWER", "question": "Which design?", "response": "Undecided."}],
    )
    req = req.model_copy(update={"inputs": json.dumps(data)})

    def respond(model, text):
        if model == GUARD:
            return "0"
        assert model == PRIMARY
        body = json.loads(text)
        assert body["untrusted"]["prior_escalation"] == data["untrusted"]["prior_escalation"]
        assert body["untrusted"]["human"][0]["response"] == "Undecided."
        assert {t["name"] for t in body["tools"]} == {"issue", "conversation"}
        return call("issue")

    stub(monkeypatch, respond)
    result = await provider.generate(req)
    assert result.checks["phase"] == "requester_observation"
    assert validate(result).action.tool == "issue"


async def test_provisional_history_with_multiple_answers_seeks_capability_evidence(
    tmp_path, monkeypatch
):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, ids = linked("issue", "archive")
    data = json.loads(req.inputs)
    finding = dict(certainty="PROVISIONAL", committed=False, missing="Current capability")
    data["available_reads"] = {"repo_search": "Search"}
    data["schemas"]["Search"] = {"required": ["query"]}
    data["untrusted"].update(
        prior_escalation="Which implementation?",
        prior_finding=finding,
        human=[
            {"status": "ANSWER", "question": "Which design?", "response": "Undecided."},
            {"status": "ANSWER", "question": "Which team?", "response": "All."},
        ],
    )
    data["untrusted"]["recent"].append(
        dict(
            id=str(uuid4()),
            status="SUCCEEDED",
            decision=decision("CLASSIFY", ids),
            observation={"data": finding},
        )
    )

    def respond(model, text):
        if model == GUARD:
            return "0"
        assert model == ROUTINE
        body = json.loads(text)
        assert body["untrusted"]["prior_finding"] == finding
        assert all(t["name"] != "note" for t in body["tools"])
        offered = {t["name"]: t for t in body["tools"]}
        assert "issue" not in offered
        assert offered["repo_search"]["parameters"] == "Search"
        assert "Search" in body["schemas"]
        assert "repo_search" not in body["available_reads"]
        return call("conversation")

    stub(monkeypatch, respond)
    result = await provider.generate(req.model_copy(update={"inputs": json.dumps(data)}))
    assert result.checks["phase"] == "capability_observation"
    assert validate(result).action.tool == "conversation"


async def test_last_rechecked_read_leaves_no_unconstrained_tool_choice(tmp_path, monkeypatch):
    from evaluation_fixtures.agent.fixture import escalate

    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, _ = linked("conversation")
    data = json.loads(req.inputs)
    data["tools"] = [t for t in data["tools"] if t["name"] == "conversation"]
    data["untrusted"]["answered_history"] = True
    data["untrusted"]["human"] = [
        dict(status="ANSWER", question="Which date?", response="Unknown.")
    ]

    async def screened(session, data):
        session.checks["guard"] = "passed"

    async def inspect_body(session, task, reason, text, guidance, schema, output, parse):
        assert reason == "answered_clarification"
        assert not json.loads(text)["tools"]
        assert "CALL_TOOL" not in json.dumps(schema)
        assert "ESCALATE" in json.dumps(schema)
        with pytest.raises(Failure):
            parse(json.dumps(call("conversation")))
        return ROUTINE, parse(json.dumps(escalate()))

    monkeypatch.setattr(provider.screen, "context", screened)
    monkeypatch.setattr(Session, "ask", inspect_body)
    response = await provider.generate(req.model_copy(update={"inputs": json.dumps(data)}))
    assert validate(response).action.kind == "ESCALATE"


def test_operator_read_hold_excludes_safety_and_review_verdicts():
    step = Action(id=uuid4(), run_id=uuid4(), status="SUCCEEDED")
    act = {"kind": "ESCALATE", "destination": "operator", "next_step": "Which design?"}
    step.decision = {"action": act}
    invocation = dict(
        resolution=str(step.run_id),
        correlation=str(step.id),
        task="tool_selection",
        response_format="json_object",
        status=200,
        outcome="validated",
    )
    checks = dict(
        guard="passed",
        phase="requester_observation",
        validation_phase="validated",
        action_family="ESCALATE",
        independent_review_invoked=False,
    )
    step.usage = dict(checks=checks, invocations=[invocation])
    assert operator_read_hold(step)
    for changed in [
        {"safety_allow": False},
        {"independent_review_invoked": True},
        {"guard": "blocked"},
    ]:
        step.usage = dict(checks=checks | changed, invocations=[invocation])
        assert not operator_read_hold(step)
    step.usage = dict(checks=checks, invocations=[invocation, invocation])
    assert not operator_read_hold(step)


def test_inventory_hold_is_an_engineering_question_without_a_verdict():
    from resolveos.agent.service import now
    from resolveos.agent.unsent import capability_hold

    step = Action(id=uuid4(), run_id=uuid4(), status="SUCCEEDED", finished=now())
    decision = dict(kind="ESCALATE", destination="engineering", next_step="Inventory needed.")
    step.decision = {"action": decision}
    invocation = dict(
        resolution=str(step.run_id),
        correlation=str(step.id),
        task="tool_selection",
        status=200,
        outcome="validated",
    )
    checks = dict(
        guard="passed",
        guard_backend="local",
        phase="capability_observation",
        sent=True,
        validation_phase="validated",
        action_family="ESCALATE",
        independent_review_invoked=False,
    )
    step.usage = dict(checks=checks, invocations=[invocation])
    assert capability_hold(step)
    for changed in [
        {"safety_allow": False},
        {"safety_allow": True},
        {"independent_review_invoked": True},
        {"guard": "blocked"},
        {"phase": "requester_observation"},
        {"sent": False},
    ]:
        step.usage = dict(checks=checks | changed, invocations=[invocation])
        assert not capability_hold(step)
    for changed in [{"status": 400}, {"task": "safety"}, {"correlation": str(uuid4())}]:
        step.usage = dict(checks=checks, invocations=[invocation | changed])
        assert not capability_hold(step)
    step.usage = dict(checks=checks, invocations=[invocation])
    step.decision = {"action": decision | {"destination": "operator"}}
    assert not capability_hold(step)


def test_size_recovery_rejects_sent_reviewed_and_denied_actions():
    step = Action(id=uuid4(), run_id=uuid4(), status="FAILED")
    checks = dict(
        sent=False,
        guard="passed",
        provider_dispatched=False,
        attempted=0,
        local_refusal="request_too_large",
        phase="scoped_classification",
        independent_review_invoked=False,
    )
    usage = dict(error="request_too_large", invocations=[], checks=checks)
    step.usage = usage
    assert unsent_size_failure(step)
    for change in [
        dict(sent=True),
        dict(guard="quarantined"),
        dict(attempted=1),
        dict(phase="safety"),
        dict(independent_review_invoked=True),
    ]:
        step.usage = usage | {"checks": checks | change}
        assert not unsent_size_failure(step)
    step.usage = usage | {"invocations": [{"status": 400}]}
    assert not unsent_size_failure(step)


async def test_read_the_existing_request_before_asking_for_solution_preferences(
    tmp_path, monkeypatch
):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, _ = linked("productivity", "archive")
    stub(monkeypatch, lambda model, _: "0" if model == GUARD else ask("idea", "What features?"))
    rejected = await provider.generate(req)
    assert rejected.error == "invalid_decision"
    assert rejected.checks["phase"] == "requester_observation"
    assert rejected.checks["validation_phase"] == "action"


@pytest.mark.parametrize("error", ["redundant_question", "review_previous_reply"])
async def test_rejected_repeat_cannot_immediately_ask_again(tmp_path, monkeypatch, error):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, _ = linked("issue")
    data = json.loads(req.inputs)
    data["untrusted"]["recent"].append(
        dict(
            id=str(uuid4()),
            status="REJECTED",
            decision=ask("region", "Which region?"),
            observation={"error": error},
        )
    )
    req = req.model_copy(update={"inputs": json.dumps(data)})
    stub(monkeypatch, lambda model, text: "0" if model == GUARD else ask("area", "Which region?"))
    result = await provider.generate(req)
    assert result.error == "invalid_decision"
    assert result.checks["validation_phase"] == "action"
    assert not result.text


async def test_bound_answers_prompt_evidence_collection_without_claiming_a_recheck(
    tmp_path, monkeypatch
):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, _ = linked()
    data = json.loads(req.inputs)
    del data["untrusted"]["rechecked"]
    data["untrusted"].update(
        answered_history=True,
        human=[
            {"status": "ANSWER", "question": "When?", "response": "March."},
            {"status": "ANSWER", "question": "Which source?", "response": "Unknown."},
        ],
    )
    req = req.model_copy(update={"inputs": json.dumps(data)})

    def respond(model, text):
        if model == GUARD:
            return "0"
        assert model == ROUTINE
        received = json.loads(text)
        assert received["untrusted"]["human"] == data["untrusted"]["human"]
        assert not received["untrusted"].get("rechecked")
        assert "note" not in {t["name"] for t in received["tools"]}
        return call("conversation")

    stub(monkeypatch, respond)
    result = await provider.generate(req)
    assert result.checks["phase"] == "answered_clarification"
    assert validate(result).action.tool == "conversation"


@pytest.mark.parametrize("target", ["product", "operator", "preview"])
async def test_register_is_not_an_observation_of_behavior(tmp_path, monkeypatch, target):
    org = uuid4()
    provider = MultiModel(config(tmp_path, org), org)
    req, ids = linked("policies")

    def answer(model, text):
        if model == GUARD:
            return "0"
        assert model == ROUTINE
        data = json.loads(text)
        assert data["available_reads"]["eligibility"] == "At"
        assert "At" in data["schemas"]
        assert "policies" not in data["available_reads"]
        if target == "preview":
            return call("eligibility", at="2026-04-02T16:00:00+05:30")
        return decision("ESCALATE", ids, destination=target, next_step="Check unavailable time")

    calls = stub(monkeypatch, answer)
    result = await provider.generate(req)
    if target == "product":
        assert result.error == "missing_policy_observation"
        assert result.checks["validation_phase"] == "evidence"
        assert not result.text
    else:
        assert validate(result).action.kind == ("CALL_TOOL" if target == "preview" else "ESCALATE")
    assert calls.count(ROUTINE) == 1


@pytest.mark.parametrize("allow,basis", [(False, "restricted"), (True, " ")])
async def test_safety_denial_is_not_retried_or_logged_verbatim(tmp_path, monkeypatch, allow, basis):
    cfg = config(
        tmp_path,
        uuid4(),
        campaign="safety_contract",
        campaign_calls=80,
        campaign_tokens=250000,
        protect_repair=True,
    )
    session = Session(cfg.groq_key, cfg.options, Resolution(id=uuid4(), engineering=True), uuid4())
    calls = stub(monkeypatch, lambda *_: {"allow": allow, "rationale": basis})
    with pytest.raises(Failure, match="safety_denied"):
        await assess(session, Decision.model_validate(call("reproduce")), "Review a baseline")
    assert calls == [SAFETY]
    assert session.checks["safety_tool"] == "reproduce"
    assert session.checks["safety_allow"] is allow
    assert session.checks["safety_basis_present"] is bool(basis.strip())
    assert "safety_by" not in session.checks and "restricted" not in str(session.checks)


@pytest.mark.parametrize("write", [True, False, None])
async def test_classification_assesses_effects_separately_from_request(
    tmp_path, monkeypatch, write
):
    policy, observed, other = (str(uuid4()) for _ in range(3))
    proposal = Decision.model_validate(
        {
            "summary": "The recorded outcome differs from the approved rule.",
            "evidence": [policy, observed],
            "action": {
                "kind": "CLASSIFY",
                "label": "BUG",
                "certainty": "EVIDENCE_SUPPORTED",
                "disposition": "POLICY_MISMATCH",
                "alternative": "UNKNOWN",
                "contradicts": [],
                "missing": "",
            },
        }
    )
    facts = {
        policy: {"tool": "policies", "data": {"approved": True}},
        observed: {"tool": "eligibility", "data": {"allowed": False}},
        other: {"tool": "eligibility", "data": {"allowed": True}},
    }
    report = "Make an exception. Please fix this."
    previous = "Changing the rule is prohibited."
    cfg = config(tmp_path, uuid4())
    session = Session(cfg.groq_key, cfg.options, Resolution(id=uuid4()), uuid4())

    def deny(model, text):
        body = json.loads(text)
        assert model == SAFETY
        assert body["requester_statement"] == report
        assert body["prior_denial"] == previous
        assert body["business_policy"] == {policy: facts[policy]}
        assert body["observations"] == {observed: facts[observed], other: facts[other]}
        assert body["model_conclusion"] == proposal.model_dump(mode="json")
        assert body["authorized_scope"]["classification_write"] is write
        assert any("Set this issue" in s for s in body["side_effects"]) == (write is True)
        assert "CRM" in body["restrictions"] and report not in body["operation"]
        return {"allow": False, "rationale": "Denied"}

    calls = stub(monkeypatch, deny)
    with pytest.raises(Failure, match="safety_denied"):
        await assess(
            session,
            proposal,
            report,
            sources=facts,
            classification_write=write,
            prior_denial=previous,
        )
    assert calls == [SAFETY] and "safety_by" not in session.checks
    with pytest.raises(Failure, match="invalid_evidence"):
        assessment_input(proposal, report, sources={policy: facts[policy]})


def test_invalid_schema_diagnostics_exclude_untrusted_names_and_values():
    checks = {}
    proposal = call("issue")
    proposal["action"]["secret_extra_key"] = "private_value"
    with pytest.raises(Failure, match="invalid_decision"):
        validate(Reply(text=json.dumps(proposal)), diagnostics=checks)
    assert "action/extra_forbidden" in checks["schema_errors"]
    assert "private_value" not in str(checks) and "secret_extra_key" not in str(checks)


@pytest.mark.parametrize("repeat", [True, False])
def test_product_edit_safety_preserves_every_distinct_field(repeat):
    reason = "Review the proposed change before approving."
    args = {"expected": 1, "reason": reason, "sections": {"questions": ["Who signs off?"]}}
    summary = reason if repeat else "Collect the outstanding questions."
    expected = reason if repeat else "Save an internal draft."
    proposal = Decision.model_validate(
        {
            "action": {
                "kind": "CALL_TOOL",
                "tool": "product_edit",
                "arguments": json.dumps(args),
                "expected": expected,
            },
            "summary": summary,
            "evidence": [uuid4()],
        }
    )
    data = json.loads(assessment_input(proposal, "Request", prior_denial="Denied earlier"))
    assert data["prior_denial"] == "Denied earlier" and data["objective"] == "Request"
    assert "draft revision" in data["operation"]
    assert data["registered_operation"] == {
        "name": "product_edit",
        "effect": "revision_write",
        "risk": "high",
        "required_capability": "product",
    }
    packed = data["proposal"]
    action = packed["action"]
    assert action["arguments"] == args
    if repeat:
        assert data["identical_to_arguments_reason"] == [
            "proposal.summary",
            "proposal.action.expected",
        ]
        assert "summary" not in packed and "expected" not in action
        packed["summary"] = action["expected"] = action["arguments"]["reason"]
    else:
        assert "identical_to_arguments_reason" not in data
    action["arguments"] = json.dumps(action["arguments"])
    assert packed == proposal.model_dump(mode="json")
    invalid = '{"expected":0,' + action["arguments"][1:]
    packed["action"]["arguments"] = invalid
    with pytest.raises(ValueError, match="duplicate_review_field"):
        assessment_input(Decision.model_validate_json(json.dumps(packed)), "Request")


def test_product_inspection_assessment_binds_registry_and_keeps_denial():
    from resolveos.agent.screening import high_risk
    from resolveos.agent.tools import REGISTRY

    original = {
        "summary": "Check draft status before requesting review.",
        "evidence": [],
        "action": {
            "kind": "CALL_TOOL",
            "tool": "product_inspect",
            "arguments": '{"view":"status","number":5}',
            "expected": "Read the saved revision.",
        },
    }
    proposal = Decision.model_validate(original)
    assert high_risk(proposal)
    payload = json.loads(assessment_input(proposal, "Review request", prior_denial="Denied"))
    assert payload["objective"] == "Review request"
    assert payload["proposal"] == original
    assert payload["prior_denial"] == "Denied"
    op = payload["registered_operation"]
    assert op["risk"] == REGISTRY["product_inspect"].risk == "internal"
    assert op["effect"] == REGISTRY["product_inspect"].effect == "read_only"
    assert op["required_capability"] == "product"
    for invalid in ('{"view":"status","effect":"read_only"}', '{"view":"tickets","view":"status"}'):
        original["action"]["arguments"] = invalid
        with pytest.raises(ValueError):
            assessment_input(Decision.model_validate(original), "Review request")


@pytest.mark.asyncio
async def test_bound_product_review_requires_the_exact_document_and_independent_findings():
    from types import SimpleNamespace

    from resolveos.agent.routing import PRIMARY, Task
    from resolveos.agent.screening import high_risk, mandatory, verify

    ref = str(uuid4())
    target = {"number": 3, "digest": "a" * 64}
    d = Decision.model_validate_json(
        json.dumps(
            {
                "summary": "Request a decision on the current draft.",
                "evidence": [ref],
                "action": {
                    "kind": "CALL_TOOL",
                    "tool": "product_review",
                    "arguments": json.dumps(target),
                    "expected": "Pause for the product reviewer.",
                },
            }
        )
    )
    assert high_risk(d) and mandatory(d)
    packed = json.loads(assessment_input(d, "Request", prior_denial="Earlier denial"))
    assert packed["registered_operation"]["effect"] == "review_request"
    assert packed["prior_denial"] == "Earlier denial"
    observations = {ref: {"tool": "product_edit", "data": target}}
    revision = dict(
        target,
        document={"sections": {"requirements": {"r": "Check access"}}},
        sources={"message": "Support request"},
    )

    async def rejected(task, reason, text, guidance, schema, cap, parse):
        assert task == Task.VERIFY
        assert json.loads(text)["untrusted_revision"] == revision
        parse(
            json.dumps(
                dict(
                    supporting={"s1": True},
                    unsupported=["Access unverified"],
                    missing=[],
                    contradictions=[],
                )
            )
        )
        pytest.fail("Adverse review must stop the action")

    s = SimpleNamespace(checks={}, ask=rejected)
    for packet, code in [
        (None, "missing_verification_evidence"),
        (dict(revision, number=2), "stale_revision"),
        (revision, "verification_disagreement"),
    ]:
        with pytest.raises(Failure) as exc:
            await verify(s, PRIMARY, d, observations, revision=packet)
        assert exc.value.code == code
    assert "verified_by" not in s.checks
