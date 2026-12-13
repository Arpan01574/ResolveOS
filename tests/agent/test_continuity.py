"""Check the boundary between a saved result and a new authorized request."""

import json
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from evaluation_fixtures.agent.fixture import call
from resolveos.agent.clarifications import answered_paraphrase
from resolveos.agent.contracts import Decision
from resolveos.agent.orchestration import history_text
from resolveos.agent.quota import Ledger
from resolveos.agent.readiness import authenticate, diagnostics
from resolveos.agent.routing import PRIMARY
from resolveos.agent.screening import assessment_input
from resolveos.core.errors import Failure
from tests.agent.test_orchestration import config


def test_replacement_key_requires_one_new_check_without_reset(tmp_path, monkeypatch):
    cfg = config(
        tmp_path,
        uuid4(),
        campaign="isolated",
        campaign_calls=80,
        campaign_tokens=250000,
        calls=16,
        tools=14,
        scans=64,
        assessments=8,
    )
    Ledger(cfg.options).preflight()
    statuses = iter([200, 200, 401])

    def check(url, **kwargs):
        assert url.endswith("/models")
        return httpx.Response(next(statuses), json={"data": [{"id": PRIMARY}]})

    monkeypatch.setattr(httpx, "get", check)
    for index in (1, 2):
        cfg.groq_key = SecretStr("gsk_" + "fixture" * 3 + str(index))
        assert authenticate(cfg)["cached"] is False
        assert authenticate(cfg)["cached"] is True
        assert diagnostics(cfg)["requests"] == index
    cfg.groq_key = SecretStr("gsk_" + "rejected" * 3)
    with pytest.raises(Failure, match="credential_not_authenticated"):
        authenticate(cfg)
    with pytest.raises(Failure, match="credential_reconciliation_required"):
        authenticate(cfg)
    assert diagnostics(cfg)["requests"] == 3
    cfg.confirm_free_plan = False
    with pytest.raises(Failure, match="provider_unavailable"):
        authenticate(cfg)


@pytest.mark.parametrize(
    ("first", "repeat", "distinct"),
    [
        (
            "Please confirm the exact dates the branch manager and analyst used for November.",
            "What exact dates did the branch manager and analyst use for November?",
            "What exact dates did the branch manager and analyst use for December?",
        ),
        (
            "Please provide the settlement date you want to use for the calculation.",
            "Which settlement date should be used for the calculation?",
            "Which posting date should be used for the calculation?",
        ),
        (
            "Could you specify whether the dashboard counts full payments or if partial payments are included?",
            "Does the dashboard count full payments or does it also include partial payments?",
            "Does the dashboard count full payments without partial payments?",
        ),
        (
            "Which date range applies to 23 accounts?",
            "What reporting window applies to 23 accounts?",
            "Which date range applies to 24 accounts?",
        ),
    ],
)
def test_saved_unknown_closes_only_the_same_scoped_question(first, repeat, distinct):
    assert answered_paraphrase(first, repeat, "Unknown.")
    assert not answered_paraphrase(first, distinct, "Unknown.")
    assert not answered_paraphrase(first, repeat, "Partial, still checking.")


def test_unavailable_dates_must_cover_both_people():
    first = "Please confirm the exact dates the coordinator and auditor used for the May target."
    proposed = "What exact dates did the coordinator and auditor use for the May target?"
    reply = (
        "The actual dates used by the coordinator and auditor are both unknown. "
        "The requested reporting period remains May 1–31, inclusive. "
        "The discrepancy remains unresolved."
    )
    assert answered_paraphrase(first, proposed, reply)
    assert not answered_paraphrase(first, proposed, reply.replace("auditor", "supervisor"))
    assert not answered_paraphrase(first, proposed, reply + " The dates were corrected.")
    assert not answered_paraphrase(first, proposed.replace("May", "June"), reply)


def test_population_must_be_the_same_when_comparing_alternatives():
    first = (
        "Could you specify whether the register counts a loan as paid only when "
        "the amount is cleared, or if partial payments are included?"
    )
    repeat = (
        "Does the register count a loan as paid only when the amount is cleared, "
        "or does it include loans with partial payments?"
    )
    assert answered_paraphrase(first, repeat, "Unknown whether partial payments count.")
    assert not answered_paraphrase(first, repeat.replace("loans", "clients"), "Unknown.")


def test_exact_response_reference_preserves_original_and_provenance():
    text = "A previous response with an explicit selection of the requested reporting scope. " * 3
    reply = dict(actor="a", message_id="original", status="ANSWER", truncated=False, response=text)
    msg = dict(actor="a", id="memory", body=text)
    source = dict(
        tools=[],
        untrusted=dict(
            answered_history=True,
            human=[reply],
            messages=[msg, msg | {"actor": "b"}, msg | {"body": text.strip()}],
        ),
    )
    original = deepcopy(source)
    result = json.loads(history_text(source))["untrusted"]
    assert source == original
    assert result["human"] == [reply]
    assert result["messages"][0] == dict(actor="a", id="memory", same_as_human_response="original")
    assert result["messages"][1:] == source["untrusted"]["messages"][1:]
    reply["truncated"] = True
    assert json.loads(history_text(source))["untrusted"]["messages"][0] == msg


def test_engineering_assessment_keeps_denial_and_registry_effects():
    proposal = Decision.model_validate(call("reproduce"))
    payload = json.loads(assessment_input(proposal, "Original request", prior_denial="Denied"))
    assert payload["prior_denial"] == "Denied"
    assert payload["objective"] == "Original request"
    assert payload["proposal"] == proposal.model_dump(mode="json")
    assert payload["registered_operation"]["effect"] == "isolated_execution"
    assert payload["registered_operation"]["risk"] == "high"
