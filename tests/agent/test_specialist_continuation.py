"""Offline regressions for bounded recovery. No external credential or network."""

import json
from datetime import UTC, datetime
from time import time
from uuid import uuid4

import pytest
from pydantic import ValidationError

from evaluation_fixtures.agent.fixture import call, classify, escalate
from evaluation_fixtures.agent.reviewer import check
from resolveos.agent import tools
from resolveos.agent.continuation import source_stall, unsent_analysis
from resolveos.agent.models import Action
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.routing import GUARD, SECONDARY, RepairLink, Resolution, Task
from resolveos.agent.runtime import Runtime
from resolveos.agent.service import actions, get_run
from resolveos.engineering.intelligence import analysis_text, engineering_input
from tests.agent.test_closure import repair_options
from tests.agent.test_orchestration import config, stub
from tests.agent.test_review_bridge import GOOD


async def test_link_is_a_distinct_protected_scope(tmp_path, monkeypatch):
    org = uuid4()
    prior = uuid4()
    cfg = config(tmp_path, org)
    cfg.options = repair_options(tmp_path, protect_repair=True)
    original = Ledger(cfg.options)
    link = RepairLink(
        organization=org, issue=uuid4(), interrupted=prior, previous_campaign="isolated"
    )
    name = f"linked_repair_{prior.hex}"
    with pytest.raises(ValidationError):
        repair_options(tmp_path, campaign=name)
    with pytest.raises(ValidationError):
        repair_options(tmp_path, campaign="other", repair_link=link, protect_repair=True)
    with pytest.raises(ValidationError):
        repair_options(tmp_path, campaign=name, repair_link=link, protect_repair=False)
    linked = Ledger(repair_options(tmp_path, campaign=name, repair_link=link, protect_repair=True))

    def answer(model, text):
        if model == GUARD:
            return "0.01"
        if "19 units" in text:
            return GOOD | {"supporting": [], "contradictions": ["Different quantity"]}
        return GOOD

    stub(monkeypatch, answer)
    assert original.preflight()["requests"] == 66
    await check(cfg, org)
    with pytest.raises(Blocked, match="repair_link_required"):
        linked.preflight(readonly=True)
    later = time() + 61
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: later)
    original.reserve(
        Resolution(id=prior, engineering=True), uuid4(), GUARD, Task.SCREEN, "objective", 496, 16
    )
    with original.snapshot() as db:
        previous = original.allowance(db)
        assert linked.engineering_review(db, org) == "passed"
        assert linked.engineering_review(db, uuid4()) == "unbound"
    assert linked.preflight(readonly=True)["requests"] == 66
    with pytest.raises(Blocked, match="repair_link_required"):
        linked.reserve(Resolution(id=uuid4()), uuid4(), GUARD, Task.SCREEN, "objective", 496, 16)
    first = uuid4()
    linked.reserve(
        Resolution(id=first, engineering=True), uuid4(), GUARD, Task.SCREEN, "objective", 496, 16
    )
    with original.snapshot() as db:
        assert previous == original.allowance(db)
        assert linked.allowance(db)["requests_left"] == 79
    with pytest.raises(Blocked, match="campaign_allocation"):
        linked.reserve(
            Resolution(id=uuid4(), engineering=True),
            uuid4(),
            GUARD,
            Task.SCREEN,
            "objective",
            496,
            16,
        )

    def continuation(failure, checkpoint=None):
        return Ledger(
            repair_options(
                tmp_path,
                campaign=name,
                protect_repair=True,
                repair_link=link.model_copy(
                    update={"source_failure": failure, "source_checkpoint": checkpoint}
                ),
            )
        )

    with pytest.raises(Blocked, match="campaign_allocation"):
        continuation(uuid4()).preflight(readonly=True)
    later += 61
    followup = continuation(first)
    assert followup.preflight(readonly=True)["requests"] == 66
    rid = uuid4()

    def debit(run):
        followup.reserve(
            Resolution(id=run, engineering=True), uuid4(), GUARD, Task.SCREEN, "objective", 496, 16
        )

    with pytest.raises(Blocked, match="campaign_allocation"):
        debit(first)
    debit(rid)
    with pytest.raises(Blocked, match="campaign_allocation"):
        debit(uuid4())
    with pytest.raises(Blocked, match="campaign_allocation"):
        followup.preflight(readonly=True)
    assert followup.preflight(readonly=True, starting=False, run=rid) == {}
    with followup.snapshot() as db:
        assert followup.allowance(db)["requests_left"] == 78
        assert followup.allowance(db)["reservation_left"] == 250000 - 2 * 512
        assert db.execute(
            "SELECT resolution FROM repair_pool WHERE campaign=?", (name,)
        ).fetchone()[0] == str(first)
        assert tuple(
            db.execute(
                "SELECT previous,resolution FROM repair_followups WHERE campaign=?", (name,)
            ).fetchone()
        ) == (str(first), str(rid))

    later += 61
    with pytest.raises(Blocked, match="campaign_allocation"):
        continuation(first, uuid4()).preflight(readonly=True)
    checkpoint = continuation(first, rid)
    assert checkpoint.preflight(readonly=True)["requests"] == 66
    current = uuid4()
    checkpoint.reserve(
        Resolution(id=current, engineering=True), uuid4(), GUARD, Task.SCREEN, "objective", 496, 16
    )
    with pytest.raises(Blocked, match="campaign_allocation"):
        checkpoint.reserve(
            Resolution(id=uuid4(), engineering=True),
            uuid4(),
            GUARD,
            Task.SCREEN,
            "objective",
            496,
            16,
        )
    with checkpoint.snapshot() as db:
        assert checkpoint.allowance(db)["requests_left"] == 77
        assert tuple(
            db.execute(
                "SELECT previous,resolution FROM repair_checkpoints WHERE campaign=?", (name,)
            ).fetchone()
        ) == (str(rid), str(current))
        assert db.execute(
            "SELECT resolution FROM repair_followups WHERE campaign=?", (name,)
        ).fetchone()[0] == str(rid)


def test_source_analysis_keeps_evidence_and_full_screening_input():
    source = dict(
        symbol="lib.py:run",
        first=4,
        end=6,
        source="def run():\n    return 1",
        sha="file",
        revision="revision",
        possible_callers=["lib.py:start"],
        calls=[],
    )
    result = source | dict(
        imports=["import typing"] * 6, signature="run()", kind="function", doc=""
    )
    inspection = dict(
        id="action",
        status="SUCCEEDED",
        decision={"action": {"tool": "inspect_symbol"}},
        observation={"data": result, "trusted": False, "truncated": False},
    )
    data = {"untrusted": {"recent": [inspection], "engineering": {"intake": {"label": "BUG"}}}}
    before = json.dumps(data)
    projected = json.loads(analysis_text(data))
    assert json.dumps(data) == before
    assert projected["untrusted"]["recent"] == [
        inspection | {"observation": inspection["observation"] | {"data": source}}
    ]
    assert projected["untrusted"]["engineering"] == data["untrusted"]["engineering"]
    inspection["observation"]["truncated"] = True
    assert json.loads(analysis_text(data)) == data


def test_only_unsent_analysis_can_resume_after_source():
    stamp = dict(finished=datetime.now(UTC), source_version=1, memory_version=2)
    inspected = Action(
        status="SUCCEEDED",
        decision={"action": {"tool": "inspect_symbol"}},
        observation={"data": {}},
        **stamp,
    )
    checks = dict(
        phase="engineering_analysis",
        guard="passed",
        provider_dispatched=False,
        attempted=0,
        receipts=[],
    )
    failure = Action(
        status="FAILED",
        decision=None,
        usage=dict(error="request_too_large", checks=checks),
        **stamp,
    )
    assert unsent_analysis([inspected, failure])
    for key, value in dict(
        phase="primary_edit",
        guard="missing",
        provider_dispatched=True,
        attempted=1,
        receipts=["id"],
    ).items():
        failure.usage["checks"] = checks | {key: value}
        assert not unsent_analysis([inspected, failure])
    failure.usage["checks"] = checks
    inspected.observation["truncated"] = True
    assert not unsent_analysis([inspected, failure])


def test_source_followup_requires_rejected_duplicate():
    def attempt(symbol, duplicate=False):
        return Action(
            status="REJECTED" if duplicate else "FAILED",
            decision={
                "action": {"tool": "inspect_symbol", "arguments": json.dumps({"symbol": symbol})}
            },
            observation={"error": "not_retryable" if duplicate else "invalid_source_or_edit"},
            finished=datetime.now(UTC),
        )

    rows = [attempt("one"), attempt("two"), attempt("two", True)]
    assert source_stall(rows)
    assert not source_stall(rows[:2])
    assert not source_stall(rows[:2] + [attempt("new", True)])
    rows[0].observation = {"error": "permission_denied"}
    assert not source_stall(rows)


def test_handoff_discovers_indexed_names_before_inspection():
    def view(recent, hint=None):
        names = ["localize", "repo_search", "inspect_symbol", "dashboard", "audit"]
        return engineering_input(
            {
                "tools": [dict(name=k, parameters=k) for k in names],
                "schemas": dict.fromkeys(names, {}),
                "untrusted": dict(
                    engineering={"intake": {"label": "BUG", "prior_inspection": hint}},
                    recent=recent,
                    budget={"used": {"executions": 0, "attempts": 0}},
                ),
            }
        )

    assert set(view([])["schemas"]) == {"localize", "repo_search"}
    assert "inspect_symbol" in view([], {"symbol": "example.py:run", "line": 0})["schemas"]
    observed = dict(
        status="SUCCEEDED",
        id="source",
        decision={"action": {"tool": "inspect_symbol"}},
        observation={"data": {"source": "pass", "symbol": "example.py:run"}},
    )
    focused = view([observed])
    assert "audit" not in focused["schemas"] and "dashboard" not in focused["schemas"]
    assert focused["untrusted"]["recent"][0]["observation"]["data"]["source"] == "pass"
    discovery = dict(
        status="SUCCEEDED",
        decision={"action": {"tool": "localize"}},
        observation={"data": {"possible": [{"symbol": "example.py:run", "start": 3, "end": 5}]}},
    )
    assert "inspect_symbol" in view([discovery])["schemas"]
    rejected = {
        "status": "FAILED",
        "decision": {"action": {"tool": "inspect_symbol", "arguments": "untrusted"}},
        "observation": {"error": "invalid_source_or_edit"},
    }
    result = view([discovery, rejected])
    assert "inspect_symbol" not in result["schemas"]
    assert "localize" in result["untrusted"]["recent"][-1]["observation"]["feedback"]
    assert "untrusted" not in result["untrusted"]["recent"][-1]["decision"]["action"]["arguments"]


@pytest.mark.integration
@pytest.mark.parametrize("error", ["invalid_evidence", "missing_policy_observation"])
async def test_reject_then_collect_missing_evidence(stores, database, tmp_path, monkeypatch, error):
    store = stores()
    agent = Runtime(store, database, config(tmp_path, store.organization_id))
    observed = []

    async def crm(name, args):
        observed.append(name)
        return {"data": {"version": 1}}

    monkeypatch.setattr(tools, "crm", crm)

    def answer(model, text):
        if model == GUARD:
            return "0.001"
        assert model != SECONDARY
        data = json.loads(text)
        u = data["untrusted"]
        if not u["recent"]:
            return call("policies")
        if len(u["recent"]) == 1:
            if error == "invalid_evidence":
                return call("issue") | dict(evidence=[str(uuid4())])
            return classify(
                "CONFIGURATION_OR_OPERATIONAL",
                "EVIDENCE_SUPPORTED",
                "INTENTIONAL_POLICY_RESTRICTION",
            )(data)
        if len(u["recent"]) == 2:
            assert u["correction"]["reason"] == error
            first = u["recent"][0]
            assert first["observation"]["data"]["data"]["version"] == 1
            names = {item["name"] for item in data["tools"]} | set(data.get("available_reads", {}))
            assert "eligibility" in names
            return call("eligibility", at="2026-03-10T16:10:00+05:30") | dict(
                evidence=[first["id"]]
            )
        return escalate()

    stub(monkeypatch, answer)
    rid = await agent.start()
    await agent.resume(rid)
    async with store.transaction("check") as u:
        rows = await actions(u, await get_run(u, rid))
        assert rows[1].status == "REJECTED" and rows[1].decision is None
        assert rows[1].observation["error"] == error
        assert rows[2].status == "SUCCEEDED" and rows[2].decision["evidence"] == [str(rows[0].id)]
        assert not rows[1].usage["checks"]["independent_review_invoked"]
    assert observed == ["policies", "eligibility"]


@pytest.mark.integration
async def test_repeated_unsupported_id_stops(stores, database, tmp_path, monkeypatch):
    store = stores()
    agent = Runtime(store, database, config(tmp_path, store.organization_id))
    stub(
        monkeypatch,
        lambda model, text: (
            "0.001" if model == GUARD else call("issue") | dict(evidence=[str(uuid4())])
        ),
    )
    result = await agent.resume(await agent.start())
    assert result["status"] == "ESCALATED"
    assert result["conclusion"]["reason"] == "invalid_evidence"
    assert result["spend"]["retries"] == 1 and result["spend"]["tools"] == 0
