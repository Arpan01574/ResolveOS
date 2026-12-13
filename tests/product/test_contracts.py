"""Pure structural checks do not grade the semantics of a generated specification."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from evaluation_fixtures.agent.fixture import call
from evaluation_fixtures.product.fixture import plan, sections
from resolveos.agent.contracts import Decision
from resolveos.agent.orchestration import enforce
from resolveos.agent.screening import high_risk, mandatory
from resolveos.core.errors import Failure
from resolveos.memory.contracts import digest
from resolveos.product.contracts import Document, Edit, Proposal, Sections, fingerprint
from resolveos.product.operations import contract
from resolveos.product.validation import changes, markdown, readiness, structure, validate_plan


@pytest.fixture
def doc():
    msg, proof, report = uuid4(), uuid4(), uuid4()
    cite = dict(actor=uuid4(), at="2026-02-01", digest="a" * 64)
    return Document(
        request=report,
        original="A new reporting capability",
        issue_version=1,
        sections=sections(str(msg), str(proof)),
        sources={msg: dict(kind="message", **cite), proof: dict(kind="archive", **cite)},
        positions={},
        conflicts=[],
        resolutions={},
        previous_approval=None,
        reviewer=uuid4(),
    )


def test_revision_and_rendering(doc):
    content = doc.model_dump(mode="json")
    assert fingerprint(content) == fingerprint(dict(reversed(list(content.items()))))
    assert readiness(doc).ready
    assert "review_measurement_plan/effort" in readiness(doc).warnings
    copy = doc.model_dump(mode="json")
    copy["sections"]["solution"]["selected"] = "generate"
    copy["sections"]["requirements"]["report"]["priority"] = "could"
    diff = changes(content, copy)
    assert (
        diff["changed"] == {"report": ["priority"]}
        and diff["decisions"]["selected"]["after"] == "generate"
    )
    assert fingerprint(content) != fingerprint(copy)
    assert "Assigned fields are prefilled" in markdown(1, fingerprint(content), content)


def test_objectives_dependencies_and_stable_ids(doc):
    reqs = doc.sections.model_dump()
    obj = reqs["requirements"]["report"]
    obj["depends"] = ["external"]
    with pytest.raises(Failure, match="invalid_dependency"):
        structure(Sections.model_validate(reqs))
    obj.update(depends=[], objective="missing")
    with pytest.raises(Failure, match="unknown_objective"):
        structure(Sections.model_validate(reqs))
    obj["objective"] = "speed"
    reqs["requirements"]["duplicate"] = obj
    with pytest.raises(Failure, match="duplicate_criterion"):
        structure(Sections.model_validate(reqs))
    with pytest.raises(ValidationError):
        Edit(expected=1, reason="Unauthorized model action", sections={}, approved=True)


def test_testability_access_and_assumptions(doc):
    s = doc.model_dump()
    s["sections"]["requirements"]["report"]["criteria"]["visible"]["then"] = "works well"
    s["sections"]["solution"]["security"] = None
    s["sections"]["assumptions"] = ["The team can issue accounts automatically"]
    gate = readiness(Document.model_validate(s))
    assert {"testable_criteria/report", "establish_constraints", "unconfirmed_assumptions"} <= set(
        gate.blockers
    )
    s["sections"]["metrics"]["effort"]["target"] = 0
    with pytest.raises(ValidationError):
        Document.model_validate(s)


def test_incomplete_coverage(doc):
    data = doc.model_dump()
    criteria = data["sections"]["requirements"]["report"]["criteria"]
    criteria["denied"] = criteria["visible"] | {"then": "Deny stale assignments"}
    proposal = Proposal.model_validate(plan(dict(number=1, digest="b" * 64)))
    with pytest.raises(Failure, match="missing_coverage"):
        validate_plan(Document.model_validate(data), proposal)


def test_guard_requires_distinct_independent_review():
    for tool in ("product_review", "ticket_plan"):
        decision = Decision.model_validate(call(tool))
        assert mandatory(decision) and high_risk(decision)
        with pytest.raises(Failure, match="independent_verification_required"):
            enforce(decision, dict(guard="passed", digest=digest(decision.model_dump_json())))
    for key in ("discovery", "solution", "requirements", "metrics", "positions", "tickets"):
        assert contract(key)["item"] in contract(key)["types"]


def test_protected_data_cannot_enter_prd(doc):
    s = doc.sections.model_dump()
    s["questions"] = ["Read evaluation_fixtures before selecting an answer"]
    with pytest.raises(Failure, match="sensitive_or_protected"):
        structure(Sections.model_validate(s))
