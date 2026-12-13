import json
from uuid import UUID

import pytest

from evaluation_fixtures.agent.fixture import (
    ask,
    call,
    classify,
    decision,
    escalate,
    evidence,
    finish,
    runtime,
)
from resolveos.agent.contracts import Answer
from resolveos.agent.gateway import Reply
from resolveos.memory.contracts import Proposal
from resolveos.memory.manager import MemoryManager

pytestmark = pytest.mark.integration


async def test_classification_support_excludes_incidental_success(stores, database):
    rt = runtime(
        stores(),
        database,
        call("issue"),
        call("questions"),
        call("repo_search", term="/productivity/"),
        classify("ENHANCEMENT", "EVIDENCE_SUPPORTED"),
        finish,
    )
    result = await rt.resume(await rt.start())
    evidence = result["classification"]
    assert evidence["committed"]
    assert len(evidence["evidence"]) == 2 and len(evidence["context"]) == 1
    assert set(evidence["evidence"]).isdisjoint(evidence["context"])


async def test_retry_context(stores, database):
    rt = runtime(stores(), database, Reply(error="context_length"), Reply(error="context_length"))
    result = await rt.resume(await rt.start())
    assert result["conclusion"]["reason"] == "context_length"
    assert result["spend"]["retries"] == 1 and len(rt.provider.requests) == 2


async def test_tool_accessible(stores, database):
    rejected = ask()
    rejected["action"]["human_only"] = False
    rt = runtime(stores(), database, rejected, call("issue"), finish)
    rid = await rt.start()
    await rt.resume(rid)
    assert any(e["detail"].get("reason") == "investigate_first" for e in await rt.events(rid))


async def test_unverified_resolution(stores, database):
    def bad(data):
        return decision(
            "RESPOND",
            evidence(data),
            summary="Issue resolved",
            next_step="Release",
            destination="requester",
        )

    rt = runtime(stores(), database, call("issue"), bad, escalate())
    rid = await rt.start()
    assert (await rt.resume(rid))["status"] == "ESCALATED"
    assert any(e["detail"].get("reason") == "unverified_resolution" for e in await rt.events(rid))


async def test_escalation_cannot_assert_completion_without_evidence(stores, database):
    unsupported = decision(
        "ESCALATE",
        [],
        summary="Use the end of the period.",
        next_step="No further action required. The date is confirmed.",
        destination="operator",
    )
    rt = runtime(stores(), database, unsupported, escalate())
    rid = await rt.start()
    assert (await rt.resume(rid))["status"] == "ESCALATED"
    assert any(e["detail"].get("reason") == "unverified_resolution" for e in await rt.events(rid))


async def test_stale_review(stores, database):
    rt = runtime(
        stores(),
        database,
        decision("REQUEST_REVIEW", category="OPERATOR", proposal="Review findings"),
    )
    rid = await rt.start()
    p = (await rt.resume(rid))["pending"]
    await MemoryManager(stores()).core.propose(Proposal(kind="claim", body="updated"))
    await rt.respond(
        rid, UUID(p["id"]), Answer(response="go", choice="APPROVE", binding=p["binding"])
    )
    assert (await rt.inspect(rid))["conclusion"]["reason"] == "stale_review"


async def test_citation_ids_and_shared_schema(stores, database, monkeypatch):
    from evaluation_fixtures.agent.runner import prompt_sizes
    from resolveos.agent import tools
    from resolveos.agent.gateway import compact_schema

    async def read(*args):
        return {"data": [], "status": 200}

    monkeypatch.setattr(tools, "crm", read)
    rt = runtime(stores(), database, call("policies"), finish)
    state = await rt.resume(await rt.start())
    assert state["status"] == "HANDOFF_REQUIRED"
    first, second = rt.provider.requests
    assert first.citations == ()
    data = json.loads(second.inputs)
    last = data["untrusted"]["recent"][-1]
    assert [str(i) for i in second.citations] == [last["id"]]
    assert last["observation"]["memory_proof_id"] != last["id"]
    for entry in data["tools"]:
        assert data["schemas"][entry["parameters"]] == compact_schema(
            tools.REGISTRY[entry["name"]].schema.model_json_schema()
        )
    measured = prompt_sizes(rt.provider.requests)
    assert (
        measured["inline_bytes"] > measured["shared_bytes"] and measured["duplicate_text_refs"] >= 2
    )


async def test_provider_cannot_cite_observations_displaced_by_questions(stores, database):
    from resolveos.agent.groq import wire_schema
    from resolveos.agent.screening import observations

    rt = runtime(
        stores(),
        database,
        call("issue"),
        call("questions"),
        ask(),
        ask(),
        call("conversation"),
        escalate(),
    )
    rid = await rt.start()
    pending = (await rt.resume(rid))["pending"]
    await rt.respond(rid, UUID(pending["id"]), Answer(response="February 2026"))
    await rt.resume(rid)
    request = rt.provider.requests[-1]
    context = json.loads(request.inputs)
    rows = context["untrusted"]["recent"]
    assert len(rows) == 5 and rows[3]["status"] == "REJECTED"
    assert [row["status"] for row in rows[:2]] == ["SUCCEEDED", "SUCCEEDED"]
    eligible = list(observations(context))
    assert eligible == [rows[-1]["id"]]
    assert wire_schema(request)["properties"]["evidence"]["items"]["enum"] == eligible


async def test_reject_and_reflect(stores, database):
    def reject(data):
        obs = data["untrusted"]["recent"]
        hypothesis = obs[-1]["observation"]["data"]["id"]
        proof = obs[0]["observation"]["data"]["records"][0]["evidence_id"]
        return call("reject", ref=hypothesis, reason="contradicted by report", evidence_id=proof)

    def reflect(data):
        return decision(
            "REFLECT",
            failed_action=data["untrusted"]["recent"][-1]["id"],
            lesson="Original report concerns totals",
            alternative="Review time filters",
        )

    rt = runtime(
        stores(),
        database,
        call("core"),
        call("note", body="Problem is visual"),
        reject,
        reflect,
        call("rejected"),
        finish,
    )
    state = await rt.resume(await rt.start())
    assert state["spend"]["reflections"] == 1
    assert "Problem is visual" in str(
        json.loads(rt.provider.requests[-1].inputs)["untrusted"]["recent"][-1]["observation"]
    )
    core = await MemoryManager(stores()).core.read()
    assert any(r.kind == "reflection" and "time filters" in r.body for r in core.records)


async def test_abandon_budget(stores, database):
    from resolveos.agent.contracts import Limits

    rt = runtime(stores(), database, ask())
    rid = await rt.start(limits=Limits(calls=1))
    p = (await rt.resume(rid))["pending"]
    fresh = runtime(stores(), database)
    await fresh.respond(rid, UUID(p["id"]), Answer(response="February"))
    state = await fresh.resume(rid)
    assert state["status"] == "BUDGET_EXHAUSTED" and not fresh.provider.requests


async def test_history_page_conflicts_and_response(stores, database):
    from evaluation_fixtures.agent.fixture import classify

    def page(data):
        msg = data["untrusted"]["recent"][0]["observation"]["data"]["message"]
        return call("page", ref=msg)

    def respond(data):
        assert (
            data["untrusted"]["recent"][-1]["observation"]["data"]["history"][0]["label"]
            == "UNKNOWN"
        )
        return decision(
            "RESPOND", evidence(data), destination="requester", next_step="Clarify totals"
        )

    rt = runtime(
        stores(),
        database,
        call("issue"),
        page,
        call("conflicts"),
        classify("UNKNOWN"),
        call("classification_history"),
        respond,
    )
    rid = await rt.start()
    state = await rt.resume(rid)
    assert state["status"] == "COMPLETED" and state["conclusion"]["verified_resolution"] is False
    assert all(
        e["detail"]["status"] == "SUCCEEDED"
        for e in await rt.events(rid)
        if e["kind"] == "ACTION_RESULT"
    )


async def test_tool_retry(stores, database, monkeypatch):
    from resolveos.agent import tools
    from resolveos.core.errors import Failure

    real = tools.dispatch
    attempts = 0

    async def unstable(*args):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise Failure(503, "temporary")
        return await real(*args)

    monkeypatch.setattr(tools, "dispatch", unstable)
    rt = runtime(stores(), database, call("issue"), call("issue"), finish)
    state = await rt.resume(await rt.start())
    assert (
        state["spend"]["retries"] == 1 and attempts == 2 and state["status"] == "HANDOFF_REQUIRED"
    )


async def test_product_classification_needs_capability_evidence(stores, database):
    rt = runtime(
        stores(), database, call("issue"), classify("NEW_FEATURE", "EVIDENCE_SUPPORTED"), escalate()
    )
    result = await rt.resume(await rt.start())
    assert not result["classification"].get("committed")
    assert "investigate_capabilities" in str(rt.provider.requests[-1])
