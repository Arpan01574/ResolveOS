"""Role consistency concerns a single proposition, never a source globally."""

from uuid import uuid4

import pytest

from evaluation_fixtures.agent.fixture import decision
from resolveos.agent.contracts import Decision, check_claim
from resolveos.core.errors import Failure


def test_independent_readings_and_claim_relative_counterevidence():
    east, west = uuid4(), uuid4()

    def claim(statement, support, against, certainty="EVIDENCE_SUPPORTED"):
        return Decision.model_validate(
            decision(
                "CLASSIFY",
                support,
                summary=statement,
                label="BUG" if certainty == "EVIDENCE_SUPPORTED" else "UNKNOWN",
                alternative="UNKNOWN",
                disposition="INVESTIGATE",
                certainty=certainty,
                contradicts=against,
                missing="" if not against else "Which reader is authoritative?",
            )
        )

    check_claim(claim("Temperature readings differ", [east, west], []))
    check_claim(claim("Both readers report freezing", [west], [east], "NEEDS_REVIEW"))
    check_claim(claim("Both readers report above freezing", [east], [west], "PROVISIONAL"))
    for support, against, code in (
        ([west], [east], "needs_review"),
        ([east], [east], "conflicting_evidence_roles"),
        ([], [], "insufficient_evidence"),
    ):
        with pytest.raises(Failure, match=code):
            check_claim(claim("The storage sensors agree", support, against))


def test_source_review_requires_every_alias_and_no_findings():
    import json

    from resolveos.agent.screening import source_review, source_schema

    cited = {"s2": uuid4(), "s1": uuid4()}
    schema = source_schema(cited)["properties"]["supporting"]
    assert set(schema["required"]) == set(cited) and not schema["additionalProperties"]
    clean = dict(supporting={"s1": True, "s2": True}, unsupported=[], contradictions=[], missing=[])
    assert set(source_review(json.dumps(clean), cited).supporting) == set(cited.values())
    for patch, reason in [
        ({"supporting": {"s1": True}}, "missing_review_key"),
        ({"supporting": {"s2": True, "u3": True}}, "unexpected_review_key"),
        ({"supporting": {"s1": True, "s2": False}}, "incomplete_support"),
        ({"supporting": {"s1": "true", "s2": True}}, "invalid_review_shape"),
        ({"supporting": ["s1", "s2"]}, "invalid_review_shape"),
        *[
            ({field: ["disputed"]}, "verification_disagreement")
            for field in ("unsupported", "missing", "contradictions")
        ],
    ]:
        with pytest.raises(Failure, match=reason):
            source_review(json.dumps(clean | patch), cited)
    with pytest.raises(Failure, match="invalid_review_shape"):
        source_review(json.dumps(clean).replace('"s1": true', '"s1": false, "s1": true'), cited)
