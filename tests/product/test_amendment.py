"""Checks the exact scope of a measurement amendment without inference."""

import copy
from uuid import UUID, uuid4

import pytest

from evaluation_fixtures.agent.fixture import call, finish
from evaluation_fixtures.flow.fixture import enroll
from evaluation_fixtures.product.fixture import ANSWER, drive, sections, start
from resolveos.agent.contracts import Decision
from resolveos.agent.routing import AmendmentScope
from resolveos.core.errors import Failure
from resolveos.memory.contracts import digest
from resolveos.product.amendment import Correction, context, edit_args, safety_delta
from resolveos.product.repository import latest, verify


@pytest.mark.integration
async def test_only_requested_fields_change_and_safety_sees_every_change(ctx, database):
    case = await start(ctx, database)
    await enroll(ctx, case.store("admin"))
    ref = await case.message("stake", ANSWER)

    def draft(data):
        proof = data["untrusted"]["recent"][-1]["id"]
        return call(
            "product_edit",
            expected=0,
            reason="Initial measurement plan",
            sections=sections(ref, proof),
        )

    await drive(case, call("repo_metadata"), draft, finish)
    store = case.store()
    text = "Pilot a report preparation timer. No current measurements are available."
    msg = UUID(await case.message("owner", text))
    async with store.transaction("inspect") as u:
        row = await latest(u)
        scope = AmendmentScope(
            organization=u.org,
            issue=u.issue,
            owner=u.actor,
            number=row.number,
            digest=row.digest,
            message=msg,
            message_digest=digest(text),
            metric="effort",
        )
        before = verify(row).model_dump(mode="json")
        doc, packet = await context(u, scope)
        assert packet["clarification"] == text
        assert set(packet["sources"]) == set(before["sources"])
        for changed in [
            dict(message=uuid4()),
            dict(prior_hold=uuid4()),
            dict(message_digest="a" * 64),
            dict(owner=uuid4()),
            dict(metric="invalid"),
            dict(number=row.number + 1),
        ]:
            with pytest.raises(Failure, match="amendment_scope_changed"):
                await context(u, scope.model_copy(update=changed))
    plan = Correction(
        action="amend_and_request_review",
        workflow="Proposed reporting pilot",
        capability="Measurement capability remains unknown.",
        method="Compare timed sessions over equal periods.",
        measurement_plan="Instrument the pilot first.",
        basis="Requester proposal for the reporting pilot.",
        reason="Reflect the new requester input.",
    )
    args = edit_args(scope, doc, plan)
    assert doc.model_dump(mode="json") == before
    assert set(args["sections"]) == {"discovery", "metrics"}
    assert str(msg) in args["sections"]["discovery"]["objectives"]["speed"]["sources"]

    def decision(value):
        return Decision.model_validate(call("product_edit", **value))

    change = await safety_delta(store, scope, decision(args))
    assert change["clarification"] == text
    assert change["base_digest"] == scope.digest and change["workflow"] == plan.workflow
    tampered = copy.deepcopy(args)
    tampered["sections"]["metrics"]["effort"]["target"] = 10
    with pytest.raises(Failure, match="amendment_scope_changed"):
        await safety_delta(store, scope, decision(tampered))
    with pytest.raises(Failure, match="amendment_scope_changed"):
        edit_args(scope, doc, plan.model_copy(update={"action": "hold"}))
    await case.message("owner", "A superseding instruction changes the scope.")
    with pytest.raises(Failure, match="amendment_scope_changed"):
        await safety_delta(store, scope, decision(args))
