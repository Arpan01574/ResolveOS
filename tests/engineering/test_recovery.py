from uuid import UUID

import pytest

from evaluation_fixtures.agent.fixture import call, escalate, runtime
from resolveos.agent.contracts import Limits
from resolveos.engineering.views import inspect_run
from resolveos.sandbox import workspace
from resolveos.sandbox.workspace import Workspace, digest, snapshot

from .test_workflow import DASH, alternative, cause, edit, scenario, simulate

pytestmark = pytest.mark.integration


async def test_unseen_variation(enrolled, monkeypatch, database, tmp_path):
    # Only this evaluator owns the source variation. No import or evaluation.
    copy = tmp_path / "export"
    files = snapshot()
    path = workspace.EDITABLE[1]
    files[path] += "\ndef retry_credit(balance, credit):\n    return balance + credit + credit\n"
    for name, content in files.items():
        f = copy / name
        f.parent.mkdir(exist_ok=True, parents=True)
        f.write_text(content, encoding="utf8")
    monkeypatch.setattr(workspace, "BASE", copy)
    monkeypatch.setenv("RESOLVEOS_ENGINEERING_BASELINE", digest(snapshot()))
    objective = DASH.model_copy(
        update=dict(
            profile="investigate_only",
            expected="Apply one retry credit",
            observed="Repeated credit on retry",
        )
    )

    def inspect(data):
        hits = data["untrusted"]["recent"][-1]["observation"]["data"]["possible"]
        assert hits[0]["symbol"].endswith("retry_credit")
        return call("inspect_symbol", symbol=hits[0]["symbol"])

    def propose(data):
        record = data["untrusted"]["recent"][-1]
        return call(
            "candidate",
            hypothesis=record["id"],
            baseline=digest(files),
            rationale="Use one credit",
            risk="Other balances",
            patch=dict(
                edits=[
                    dict(path=path, before="balance + credit + credit", after="balance + credit")
                ]
            ),
        ) | dict(evidence=[record["id"]])

    def explain(data):
        d = cause(data)
        import json

        args = json.loads(d["action"]["arguments"])
        args.update(cause="Duplicate arithmetic in a retry", reproduction="Inspect a single credit")
        d["action"]["arguments"] = json.dumps(args)
        return d

    rt = runtime(
        enrolled,
        database,
        call("localize", query="retry credit"),
        inspect,
        explain,
        propose,
        call("verify_candidate"),
    )
    rid = await rt.start(engineering=objective)
    result = await rt.resume(rid)
    view = await inspect_run(enrolled, rid)
    assert result["conclusion"]["reason"] == "INSUFFICIENT_VERIFICATION"
    assert len(view["attempts"]) == 1 and not view["attempts"][0]["verified"]
    assert view["receipts"] == [] and snapshot() == files


async def test_cancel_after_reserve(enrolled, database, monkeypatch):
    launches = simulate(monkeypatch)
    rt = runtime(enrolled, database, call("reproduce"))
    rid = await rt.start(engineering=DASH)
    await rt.decide(rid, 1)
    await rt.reserve_or_execute(rid, 1)
    await rt.cancel(rid)
    await rt.execute(rid, 1)
    assert not launches and (await rt.inspect(rid))["status"] == "CANCELLED"


async def test_partial_at_limit(enrolled, database, monkeypatch):
    simulate(monkeypatch)
    rt = runtime(enrolled, database, *alternative())
    rid = await rt.start(engineering=DASH, limits=Limits(calls=5))
    result = await rt.resume(rid)
    view = await inspect_run(enrolled, rid)
    assert result["status"] == "BUDGET_EXHAUSTED"
    assert view["attempts"][0]["outcome"] == "FAILED"
    summary = view["escalation"]
    assert summary["reason"] and summary["uncertainty"] and summary["evidence"]
    assert summary["checks"][-1]["outcome"] == "FAILED"
    assert summary["checks"][-1]["candidate"] == view["attempts"][0]["candidate"]
    assert "diff" not in str(summary) and "problem" not in summary
    assert Workspace.load(UUID(view["attempts"][0]["workspace"])).diff()
    assert view["publication"] is None


async def test_reflection_required(enrolled, database, monkeypatch):
    simulate(monkeypatch)
    rt = runtime(
        enrolled,
        database,
        *alternative()[:5],
        *scenario()[1:3],
        edit("reference_patches/001.json"),
        escalate(),
    )
    rid = await rt.start(engineering=DASH)
    await rt.resume(rid)
    details = await inspect_run(enrolled, rid)
    assert len(details["attempts"]) == 1
    assert "reflect_and_revise_first" in {x["error"] for x in details["blockers"]}
