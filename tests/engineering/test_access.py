import asyncio
import json
import os
import subprocess
import sys
from uuid import UUID

import pytest

from resolveos.agent.dispatch import Session, estimate, message
from resolveos.agent.gateway import Config
from resolveos.agent.routing import MODELS, PROFILE, Task
from resolveos.agent.runtime import Runtime
from resolveos.core.errors import Failure
from resolveos.engineering.publication import publish
from resolveos.engineering.views import inspect_run
from resolveos.sandbox.workspace import EDITABLE, Workspace

from .test_workflow import DASH, pending, scenario, simulate

pytestmark = pytest.mark.integration


async def test_api(enrolled, database, monkeypatch, ctx, issue):
    simulate(monkeypatch)
    rt, rid, iid, answer = await pending(enrolled, database)
    path = f"{issue}/agent/runs/{rid}/engineering"

    async def get(role, extra=""):
        return await ctx.client.get(path + extra, headers=ctx.auth(role))

    assert set((await get("owner")).json()) == {"run", "status", "closed"}
    assert (await get("outside")).status_code in (403, 404)
    detail = (await get("engineer")).json()
    assert detail["pending"]["binding"] == answer.binding
    attempt = detail["attempts"][0]
    extra = "/attempts/" + attempt["id"]
    assert (await get("owner", extra)).status_code == 403
    assert (await get("admin", extra)).json()["verification"]["assessment"]["outcome"] == "PASSED"
    await rt.respond(rid, iid, answer)
    ws = Workspace.load(UUID(attempt["workspace"]))
    ws.files[EDITABLE[0]] += "# post verification change\n"
    ws.save()
    assert not (await inspect_run(enrolled, rid))["attempts"][0]["verified"]
    with pytest.raises(Failure):
        await publish(enrolled, rid)


@pytest.mark.parametrize("choice", ["CHANGES", "TESTS", "REINVESTIGATE", "DENY"])
async def test_feedback(enrolled, database, monkeypatch, choice):
    simulate(monkeypatch)
    rt, rid, iid, answer = await pending(enrolled, database)
    await rt.respond(rid, iid, answer.model_copy(update=dict(choice=choice)))
    assert (await inspect_run(enrolled, rid))["publication"]["status"] == choice
    with pytest.raises(Failure):
        await publish(enrolled, rid)


async def test_repair_budget_before_generation(enrolled, database, tmp_path, monkeypatch):
    from resolveos.agent.quota import Ledger
    from resolveos.agent.routing import PRIMARY, Resolution
    from tests.agent.test_orchestration import config, stub

    cfg = config(
        tmp_path,
        enrolled.organization_id,
        campaign="isolated",
        campaign_calls=80,
        campaign_tokens=250000,
        calls=16,
        tools=14,
        scans=64,
        assessments=8,
    )
    calls = stub(monkeypatch, lambda *_: pytest.fail("Unexpected provider request"))
    rt = Runtime(enrolled, database, cfg)
    limited = cfg.options.model_copy(update={"campaign_calls": 60})
    with pytest.raises(Failure, match="campaign_allocation"):
        await Runtime(enrolled, database, cfg.model_copy(update={"options": limited})).start(
            engineering=DASH
        )
    run = await rt.start(engineering=DASH)
    ledger = Ledger(cfg.options)
    ledger.reserve(
        Resolution(id=run, engineering=True), run, PRIMARY, Task.REASON, "test", 6000, 500
    )
    other = cfg.options.model_copy(update={"campaign": "unrelated"})
    with pytest.raises(Failure, match="campaign_changed"):
        await Runtime(enrolled, database, cfg.model_copy(update={"options": other})).resume(run)
    assert len(ledger.history(run)) == 1 and calls == []
    await rt.cancel(run)


async def test_gateway_envelopes(enrolled, stores, database, monkeypatch, tmp_path):
    # No HTTP calls. Run the deployed schemas, screening, risk checks and role selection.
    from pydantic import SecretStr

    from resolveos.agent.routing import Options

    simulate(monkeypatch)
    items = scenario()
    sizes = []

    async def ask(self, task, route, text, instructions, schema, output, parse):
        model = self.options.targets(task)[0]
        size = estimate(message(model, task, text, instructions, schema, output)) + output
        sizes.append((task.value, size, MODELS[model].quota[2]))
        if task == Task.SCREEN:
            return model, parse("0")
        if task == Task.SAFETY:
            return model, parse(
                json.dumps(dict(allow=True, rationale="Scoped synthetic operation"))
            )
        if task == Task.VERIFY:
            packet = json.loads(text)
            return model, parse(
                json.dumps(
                    dict(
                        candidate_digest=packet["candidate_digest"],
                        verification=packet["verification"],
                        supporting=dict.fromkeys(packet["evidence"], True),
                        addresses_problem=True,
                        evidence_consistent=True,
                        concerns=[],
                        requires_more_tests=False,
                        recommendation="ACCEPT",
                    )
                )
            )
        item = items.pop(0)
        data = json.loads(text)
        assert "reference_patches" not in text and "failed_patch_examples" not in text
        if callable(item):
            item = item(data)
        return model, parse(item.text if hasattr(item, "text") else json.dumps(item))

    monkeypatch.setattr(Session, "ask", ask)
    for name, value in dict(
        ENABLED="true",
        DRY_RUN="false",
        OWNER="fixture",
        REPOSITORY="demo",
        PUBLISHER=str(enrolled.user_id),
        ORGANIZATION=str(enrolled.organization_id),
        REVISION="c" * 40,
        TOKEN="fixture",
    ).items():
        monkeypatch.setenv("RESOLVEOS_GITHUB_" + name, value)
    calls = []

    async def interrupted(self, ws, target, preview, *, reconcile):
        calls.append(reconcile)
        raise Failure(502, "github_response_unknown")

    monkeypatch.setattr("resolveos.engineering.github.GitHub.publish", interrupted)
    cfg = Config(
        _env_file=None,
        provider="groq_free",
        model=PROFILE,
        organization=enrolled.organization_id,
        crm_organization=enrolled.organization_id,
        live_eval_enabled=True,
        synthetic_only=True,
        confirm_free_plan=True,
        GROQ_API_KEY=SecretStr("gsk_" + "fixture"),
        options=Options(
            ledger=tmp_path / "offline.sqlite3",
            campaign="test",
            campaign_calls=80,
            campaign_tokens=250000,
            calls=16,
            tools=14,
            scans=64,
            assessments=8,
        ),
        context_window=32000,
    )
    rt = Runtime(enrolled, database, cfg)
    rid = await rt.start(engineering=DASH)
    result = await rt.resume(rid)
    assert result["status"] == "WAITING_FOR_REVIEW", result
    assert all(n <= cap for task, n, cap in sizes), [x for x in sizes if x[1] > x[2]]
    from resolveos.agent.contracts import Answer

    p = result["pending"]
    with pytest.raises(Failure):
        await publish(enrolled, rid)
    approval = Answer(response="Review only", choice="APPROVE", binding=p["binding"])
    with pytest.raises(Failure, match="independent_human_required") as denied:
        await rt.respond(rid, UUID(p["id"]), approval)
    assert denied.value.status == 403
    reviewer = Runtime(stores("engineer"), database, cfg)
    await reviewer.respond(rid, UUID(p["id"]), approval)
    monkeypatch.setenv("RESOLVEOS_GITHUB_BASE", "different")
    with pytest.raises(Failure):
        await publish(enrolled, rid)
    monkeypatch.setenv("RESOLVEOS_GITHUB_BASE", "main")
    assert (await publish(enrolled, rid))["status"] == "UNKNOWN_OUTCOME"
    scope = [enrolled.organization_id, enrolled.user_id, enrolled.issue_id, rid]
    # A second process exits after reserving read-only reconciliation.
    child = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "tests.engineering.reconcile", *map(str, scope)],
        env={**os.environ, "DATABASE_URL": database},
        timeout=30,
    )
    assert child.returncode == 73
    assert (await inspect_run(enrolled, rid))["publication"]["status"] == "PUBLISHING"
    assert (await publish(enrolled, rid))["status"] == "UNKNOWN_OUTCOME"
    assert calls == [False, True]
