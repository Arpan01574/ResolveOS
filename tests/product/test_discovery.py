"""A, D, E and G exercise real PostgreSQL, CRM, archive and registered graph actions."""

import pytest

from evaluation_fixtures.agent.fixture import ask, call, classify, decision, evidence, finish
from evaluation_fixtures.agent.runner import crm_server
from evaluation_fixtures.agent.runner import database as crm_database
from evaluation_fixtures.product.fixture import (
    AI,
    ANSWER,
    drive,
    propose,
    review,
    sections,
    start,
    target,
)
from resolveos.core.errors import Failure
from resolveos.memory.manager import MemoryManager
from resolveos.product.contracts import Release
from resolveos.product.tickets import release

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("usage")]


@pytest.fixture(scope="module")
def seeded():
    with crm_database():
        yield


async def test_productivity_recovery(ctx, database, seeded, record_property):
    c = await start(ctx, database)
    await MemoryManager(c.store("admin")).archive.load_crm("operations.md")
    first = await drive(
        c,
        call("conversation"),
        call(
            "product_edit",
            expected=0,
            reason="Document unknowns",
            sections={"questions": ["Which manual step should change?"]},
        ),
        ask(
            "workflow", "Which manual activity should take less time and what access limits apply?"
        ),
    )
    assert first["objective"] == AI and first["status"] == "WAITING_FOR_INPUT"
    assert (await c.view("document"))["document"]["sections"]["questions"]
    assert (await c.decide("ANSWER", role="stake", reason=ANSWER)).status_code == 200

    def revision(data):
        rows = data["untrusted"]["recent"]
        assert data["untrusted"]["human"][0]["response"] == ANSWER
        assert rows[-4]["status"] == "SUCCEEDED"
        report, doc, repo = rows[-3:]
        assert doc["observation"]["data"]["hits"] and repo["observation"]["data"]["digest"]
        stats = report["observation"]["data"]["data"]
        record_property("productivity", stats)
        owner = data["untrusted"]["human"][0]["message_id"]
        content = sections(
            owner,
            doc["id"],
            observed=(report["id"], stats["activity_seconds"]["REPORT_PREPARATION"]),
        )
        content["solution"]["feasibility"]["sources"] = [repo["id"], doc["id"]]
        content["discovery"]["capabilities"]["statement"] = (
            "Authorized users have JSON reporting. Downloadable exports and automatic summaries are unavailable."
        )
        return call(
            "product_edit",
            expected=1,
            reason="Evaluate the reporting pilot",
            sections=content | {"questions": []},
        )

    def recover(data):
        assert ANSWER in str(data["untrusted"]["recent"][-1]["observation"])
        return call("productivity")

    async with crm_server():
        pending = await drive(
            c,
            call("questions"),
            recover,
            call("archive", query="Productivity", mode="lexical", policy=True),
            call("repo_metadata"),
            revision,
            review,
        )
    assert pending["status"] == "WAITING_FOR_REVIEW"
    draft = (await c.view("document"))["document"]
    metric = draft["sections"]["metrics"]["effort"]
    observation = await c.view("source", source=metric["source"])
    assert (
        observation["content"]["data"]["activity_seconds"]["REPORT_PREPARATION"] == metric["value"]
    )
    assert (await c.view())["state"] == "WAITING_FOR_REVIEW"
    from resolveos.agent.models import Run
    from resolveos.product.contracts import Edit
    from resolveos.product.repository import get
    from resolveos.product.revisions import save

    for change in (
        {"value": metric["value"] + 1},
        {"population": "one agent"},
        {"window": "yesterday"},
        {"unit": "count"},
    ):
        with pytest.raises(Failure, match="baseline_mismatch"):
            async with c.store().transaction("tamper", write=True) as u:
                await save(
                    u,
                    await get(u, Run, c.run),
                    Edit(
                        expected=2,
                        reason="Invalid baseline",
                        sections={"metrics": {"effort": metric | change}},
                    ),
                )
    with pytest.raises(Failure, match="forbidden"):
        await c.view("source", role="stake", source=metric["source"])
    assert (await c.decide()).status_code == 200
    ended = await drive(c, propose, finish)
    assert ended["status"] == "HANDOFF_REQUIRED"
    row = await c.view()
    plans = await c.view("plans")
    issued = await release(c.store(), Release(**target(row), plan=plans["plans"][0]["plan"]))
    assert len(issued) == 2 and (await c.view("handoff"))["ready"]
    assert len((await c.view("history"))["revisions"]) == 2
    assert "Assigned fields are prefilled" in (await c.view("markdown"))["markdown"]
    assert (await c.view("trace"))["trace"][0]["criteria"]["visible"] == [
        str(issued[k]) for k in sorted(issued)
    ]
    events = await c.agent.events(c.run)
    if len(events) == 50:
        events.extend(await c.agent.events(c.run, after=events[-1]["sequence"]))
    results = [e["detail"] for e in events if e["kind"] == "ACTION_RESULT"]
    assert sum(e["name"] == "ASK_USER" for e in results) == 1
    record_property("tools_ms", [(e["name"], e["duration_ms"]) for e in results])
    doc = (await c.view("document"))["document"]
    record_property(
        "example",
        dict(
            problem=doc["sections"]["discovery"]["problem"]["statement"],
            choice=doc["sections"]["solution"]["selected"],
            requirements=list(doc["sections"]["requirements"]),
            criteria=list(doc["sections"]["requirements"]["report"]["criteria"]),
            target=doc["sections"]["metrics"]["effort"]["target"],
            tickets=list(issued),
        ),
    )
    record_property("spend", ended["spend"])


async def test_insufficient(ctx, database):
    c = await start(ctx, database, "Can we improve the reporting experience?")
    result = await drive(
        c,
        call("conversation"),
        call(
            "product_edit",
            expected=0,
            reason="Missing objective",
            sections={"questions": ["Which workflow causes delays?"]},
        ),
        review,
        call("product_inspect"),
        finish,
    )
    assert result["status"] == "HANDOFF_REQUIRED"
    info = await c.view()
    assert {"establish_problem", "unanswered_questions", "measure_objectives"} <= set(
        info["blockers"]
    )
    assert not (await c.view("handoff"))["ready"]
    assert not (await c.view("tickets"))["tickets"]
    assert any(e["detail"].get("reason") == "not_reviewable" for e in await c.agent.events(c.run))


async def test_existing_capability(ctx, database, seeded):
    c = await start(ctx, database, "Add a way for a manager to view connected call counts.")
    await MemoryManager(c.store("admin")).archive.load_crm("operations.md")

    def explain(data):
        assert "connected" in str(data["untrusted"]["recent"][-3]["observation"])
        return decision(
            "RESPOND",
            evidence(data),
            summary="The existing productivity report includes connected attempts.",
            destination="requester",
            next_step="Use the connected count for the selected period",
        )

    async with crm_server():
        result = await drive(
            c,
            call("issue"),
            classify("NEW_FEATURE"),
            call("productivity"),
            call("archive", query="CONNECTED", mode="lexical", policy=True),
            classify("CONFIGURATION_OR_OPERATIONAL"),
            explain,
        )
    assert result["status"] == "COMPLETED"
    assert "CONFIGURATION_OR_OPERATIONAL" in str(result["classification"])
    assert not (await c.view("history"))["revisions"]


async def test_held_out_partial(ctx, database):
    c = await start(ctx, database, "Can regional teams see translated month-end notices?")
    await drive(
        c,
        call("conversation"),
        ask("audience", "Which regional teams and notice types are affected?"),
    )
    assert (
        await c.decide("PARTIAL", role="owner", reason="Only eastern branch managers.")
    ).status_code == 200
    second = await drive(
        c,
        call("questions"),
        ask("notice", "Which notices need translation, and into which languages?"),
    )
    assert second["status"] == "WAITING_FOR_INPUT"
    assert (
        await c.decide("ANSWER", role="owner", reason="Monthly reminders in Bengali.")
    ).status_code == 200
    await drive(
        c,
        ask("notice", "Which notices need translation, and into which languages?"),
        call("questions"),
        finish,
    )
    events = await c.agent.events(c.run)
    assert any(e["detail"].get("reason") == "redundant_question" for e in events)
    assert not (await c.view("history"))["revisions"]


async def test_duplicate_signal(ctx, database):
    title = "Regional branch managers need monthly reminder translations"
    first = await start(ctx, database, title)
    second = await start(ctx, database, title)
    result = await drive(
        second,
        call("duplicates", query="reminder translations"),
        classify("DUPLICATE", disposition="POTENTIAL_DUPLICATE"),
        finish,
    )
    assert "DUPLICATE" in str(result["classification"])
    assert not (await first.view("history"))["revisions"]
    assert not (await second.view("history"))["revisions"]


async def test_superseded_policy(ctx, database):
    from datetime import UTC, datetime

    from resolveos.memory.archive import Submission

    c = await start(ctx, database, "Add daily reconciliation to reports")
    archive = MemoryManager(c.store("admin")).archive
    initial = Submission(
        key="reconciliation",
        category="policy",
        title="Reporting",
        body="Reconcile through the current daily register",
        starts=datetime.now(UTC),
        approval="approved",
        private=False,
    )
    previous = await archive.publish(initial)
    msg = await c.message("stake", "Improve assigned report preparation")

    def edit(data):
        proof = data["untrusted"]["recent"][-1]["id"]
        return call(
            "product_edit",
            expected=0,
            reason="Proposed reconciliation",
            sections=sections(msg, proof),
        )

    await drive(c, call("archive", query="reconcile", mode="lexical", policy=True), edit, review)
    await archive.publish(
        initial.model_copy(
            update={
                "body": "Reconcile only after month end",
                "starts": datetime.now(UTC),
                "replaces": previous.id,
            }
        )
    )
    assert (await c.decide()).status_code == 409
    assert "refresh_policy_sources" in (await c.view())["blockers"]


async def test_historical_consolidation(ctx, database):
    from evaluation_fixtures.product.fixture import ready
    from resolveos.memory.sources import Query
    from resolveos.product.contracts import Target
    from resolveos.product.governance import archive

    c = await start(ctx, database)
    await ready(c)
    q = Query(tier="archive", query="prefill", mode="lexical")
    t = Target(**target(await c.view()))
    with pytest.raises(Failure, match="approval_required"):
        await archive(c.store("admin"), t)
    await c.decide()
    receipt = await archive(c.store("admin"), t)
    assert await archive(c.store("admin"), t) == receipt
    assert (await MemoryManager(c.store()).search(q)).hits
    for role in ("owner", "stake"):
        m = MemoryManager(c.store(role))
        assert not (await m.search(q)).hits
        with pytest.raises(Failure, match="not_found"):
            await m.archive.original(receipt)
