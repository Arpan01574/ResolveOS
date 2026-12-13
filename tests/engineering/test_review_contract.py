"""Exercise the actual reviewer gateway, binding and refusal policy without inference."""

import json
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from resolveos.agent import groq
from resolveos.agent.dispatch import Session
from resolveos.agent.routing import PRIMARY, SECONDARY, Options, Resolution
from resolveos.core.errors import Failure
from resolveos.engineering.intelligence import independent
from resolveos.engineering.review import public
from tests.agent.test_dispatch import ok


def test_private_report_and_numeric_comparison_do_not_leak_into_public_preview():
    from resolveos.agent.intake import repair_objective

    facts = dict(
        label="BUG",
        committed=True,
        evidence=["one"],
        comparison=dict(
            scope={},
            definition=str(uuid4()),
            basis="SETTLED",
            observed=[15000000, 3],
            expected=[12000000, 2],
        ),
    )
    objective = repair_objective(
        "collection_dashboard", "Contact [private] at reviewer@example.test", facts
    )
    assert "15,000,000" in public(objective.observed) and "12,000,000" in public(objective.expected)
    assert "private" not in objective.observed
    with pytest.raises(Failure):
        public("contact reviewer@example.test")
    with pytest.raises(ValidationError, match="assessment_allocation_required"):
        Options(assessments=11)


async def test_patch_review_binding_and_transport_retry(tmp_path, monkeypatch):
    packet = dict(
        candidate_digest="a" * 64,
        verification=str(uuid4()),
        risk="Check another reporting window",
        diff="--- a/view.py\n+++ b/view.py\n@@ -1 +1 @@\n-old\n+new\n--- a/report.py\n+++ b/report.py\n@@ -4 +4 @@\n-old\n+new",
        hypothesis={"cause": "Inconsistent selection"},
        checks={"fail_to_pass": ["total"], "pass_to_pass": ["policy"]},
        evidence={str(uuid4()): "Observed mismatch", str(uuid4()): "Read approved definition"},
    )
    report = dict(
        candidate_digest=packet["candidate_digest"],
        verification=packet["verification"],
        addresses_problem=True,
        evidence_consistent=True,
        concerns=[],
        requires_more_tests=False,
        recommendation="ACCEPT",
        supporting={"s1": True, "s2": True},
    )
    calls = []
    raw = json.dumps(report)

    async def exchange(key, body, seconds):
        assert body["model"] == SECONDARY
        assert set(json.loads(body["messages"][-1]["content"])["evidence"]) == {"s1", "s2"}
        calls.append(body["response_format"]["type"])
        if reject_format and len(calls) == 1:
            return httpx.Response(400, json={"error": {"code": "json_validate_failed"}})
        return ok(SECONDARY, raw if len(calls) == 1 else json.dumps(report))

    monkeypatch.setattr(groq, "exchange", exchange)

    def session():
        return Session(
            SecretStr("offline"),
            Options(ledger=tmp_path / uuid4().hex),
            Resolution(id=uuid4()),
            uuid4(),
        )

    reject_format = True
    valid = session()
    await independent(valid, packet, PRIMARY)
    assert calls == ["json_schema", "json_object"] and valid.checks["reviewer"] == SECONDARY
    reject_format = False
    for rejected in [
        "{",
        json.dumps({k: v for k, v in report.items() if k != "concerns"}),
        raw.replace('"s1": true', '"s1": false, "s1": true'),
        *(
            json.dumps(report | delta)
            for delta in [
                dict(verification=str(uuid4())),
                dict(candidate_digest="f" * 64),
                dict(supporting={}),
                dict(supporting={"s1": True}),
                dict(supporting={"s1": True, "s3": True}),
                dict(supporting={"s1": False, "s2": True}),
                dict(recommendation="REVISE"),
                dict(evidence_consistent=False),
                dict(concerns=["Contradictory evidence"]),
            ]
        ),
    ]:
        raw = rejected
        calls.clear()
        with pytest.raises(Failure):
            await independent(session(), packet, PRIMARY)
        assert len(calls) == 1
    calls.clear()
    with pytest.raises(Failure, match="independent_review_required"):
        await independent(session(), packet, SECONDARY)
    with pytest.raises(Failure, match="request_too_large"):
        await independent(session(), packet | {"diff": "x" * 29000}, PRIMARY)
    assert not calls


@pytest.mark.integration
async def test_no_substituted_provider_for_metered_configuration(enrolled, database, tmp_path):
    from evaluation_fixtures.agent.fixture import Script
    from resolveos.agent.gateway import Config
    from resolveos.agent.runtime import Runtime
    from tests.agent.test_orchestration import config

    for cfg in (
        config(tmp_path, enrolled.organization_id),
        Config(_env_file=None, provider="openai", model="controlled"),
    ):
        with pytest.raises(Failure, match="provider_mismatch"):
            await Runtime(enrolled, database, cfg, provider=Script()).start()
        if cfg.provider == "groq_free":
            assert not cfg.options.ledger.is_file()
