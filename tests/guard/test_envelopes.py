"""Measure serialization at the dispatch boundary. No API, provider ledger or model answers."""

import json
from uuid import uuid4

import pytest
from pydantic import SecretStr

from evaluation_fixtures.agent.fixture import call, runtime
from evaluation_fixtures.flow.fixture import report
from evaluation_fixtures.product.fixture import propose, ready, start
from resolveos.agent import orchestration
from resolveos.agent.dispatch import Session, encode, estimate, message
from resolveos.agent.planner import build
from resolveos.agent.quota import Blocked
from resolveos.agent.routing import MODELS, PRIMARY, PROFILE, Options, Resolution, Task
from resolveos.agent.service import bound, get_run
from resolveos.core.errors import Failure
from resolveos.engineering.intelligence import independent
from resolveos.sandbox.workspace import digest, snapshot
from tests.agent.test_orchestration import config
from tests.engineering.test_workflow import DASH


async def test_final_payload_budget(tmp_path):
    cfg = Options(ledger=tmp_path / "absent")
    session = Session(
        SecretStr("offline"), cfg, Resolution(id=uuid4()), uuid4(), context_window=4096
    )
    body = message(PRIMARY, Task.REASON, "abc" * 4000, "system", {"type": "object"}, 500)
    with pytest.raises(Blocked, match="request_too_large"):
        await session.one(PRIMARY, Task.REASON, "test", body, str, 0, False)
    assert not cfg.ledger.exists()


@pytest.mark.integration
async def test_offline_final_envelopes(ctx, database, tmp_path, monkeypatch):
    monkeypatch.setenv("RESOLVEOS_ENGINEERING_ORG", str(ctx.org.id))
    monkeypatch.setenv("RESOLVEOS_ENGINEERING_BASELINE", digest(snapshot()))
    cfg = config(tmp_path, ctx.org.id)
    provider = orchestration.MultiModel(cfg, ctx.org.id)
    captured = []
    scans = 0

    def size(x):
        return len(encode(x).encode())

    async def measure(self, task, route, text, instructions, schema, output, parse):
        nonlocal scans
        model = self.options.targets(task)[0]
        body = message(model, task, text, instructions, schema, output)
        if task == Task.SCREEN:
            scans += 1
            return model, parse("0")
        units = estimate(body)
        ceiling = min(MODELS[model].window, self.options.quota(model)[2], cfg.context_window)
        data = json.loads(text)
        u = data.get("untrusted", {})
        captured.append(
            dict(
                ceiling=ceiling,
                model=model,
                task=task.value,
                bytes=size(body),
                input=units,
                output=output,
                instructions=len(instructions.encode()),
                schema=size(schema),
                tools=size(data.get("tools", [])) + size(data.get("schemas", {})),
                history=size(u.get("messages", [])) + size(u.get("human", [])),
                objective=size(u.get("objective", "")),
                memory=size(data.get("memory", [])),
                actions=size(u.get("recent", [])),
                product=size(u.get("product", {})),
                evidence=size(data.get("checks", {})),
                repo=size(data.get("diff", "")),
                avoided=self.checks.get("screen_avoided", 0),
            )
        )
        raise Failure(422, "measured")

    monkeypatch.setattr(Session, "ask", measure)
    cases = {}

    async def initial(text, engineering=None):
        store = await report(ctx, text)
        rt = runtime(store, database)
        rid = await rt.start(engineering=engineering)
        async with store.transaction("envelope") as u:
            run = await get_run(u, rid)
            scope = await bound(u, run, u.org)
            return await build(scope, run, [], cfg, uuid4())

    for name, objective in [
        ("routine", "Show the issue tracker status"),
        ("classification", "I need a dashboard of successful payments"),
        ("clarification", "Improve productivity"),
        ("reopened", "Investigate the reopened dashboard discrepancy"),
    ]:
        cases[name] = await initial(objective)
    cases["localisation"] = await initial("Investigate incorrect dashboard totals", DASH)
    data = json.loads(cases["localisation"].inputs)
    # Use the delegated schema from the registry before engineering stage selection.
    from resolveos.agent.gateway import compact_schema
    from resolveos.agent.tools import REGISTRY

    schema = REGISTRY["candidate"].schema.model_json_schema()
    data["tools"].append(
        dict(
            name="candidate",
            parameters=schema["title"],
            description=REGISTRY["candidate"].description,
        )
    )
    data["schemas"][schema["title"]] = compact_schema(schema)
    data["untrusted"]["recent"] = [
        dict(
            id=str(uuid4()),
            status="SUCCEEDED",
            decision=call(name),
            observation=dict(data={"excerpt": "settled totals", "reference": "a" * 64}),
        )
        for name in ("inspect_symbol", "hypothesis")
    ]
    cases["patch"] = cases["localisation"].model_copy(update={"inputs": encode(data)})
    c = await start(ctx, database)
    async with c.store().transaction("envelope") as u:
        run = await get_run(u, c.run)
        cases["discovery"] = await build(await bound(u, run, u.org), run, [], cfg, uuid4())
    await ready(c)
    assert (await c.decide()).is_success
    from evaluation_fixtures.agent.fixture import finish

    agent = c.worker(propose, finish)
    await agent.resume(c.run)
    # Use actual stored revision, human response and prior tool observation.
    cases["tickets"] = agent.provider.requests[0]
    for stage in ("synthesis", "revision", "conflict"):
        doc = json.loads(cases["tickets"].inputs)
        doc["untrusted"]["human"].append(
            dict(
                key=stage,
                status="ANSWERED",
                response={
                    "revision": "Change only the reporting window",
                    "synthesis": "Combine approved requirements",
                    "conflict": "Compare the disputed delivery dates",
                }[stage],
            )
        )
        doc["untrusted"]["product"].update(state="DRAFT", decision=None)
        if stage == "conflict":
            doc["untrusted"]["product"]["conflicts"] = [{"key": "date", "state": "unresolved"}]
        cases[stage] = cases["tickets"].model_copy(update={"inputs": encode(doc)})
    for stage, base in (("historical", "clarification"), ("large_revision", "revision")):
        req = cases[base]
        enriched = json.loads(req.inputs)
        enriched["untrusted"].setdefault("human", []).append(
            dict(
                key="reporting",
                status="ANSWER",
                question="Which population?",
                response="Field team only",
                message_id=str(uuid4()),
            )
        )
        if stage == "large_revision":
            enriched["untrusted"]["product"]["changes"] = [
                {
                    "section": n,
                    "source": str(uuid4()),
                    "request": "Compare the regional aggregate with its approved monthly target.",
                }
                for n in range(5)
            ]
        cases[stage] = req.model_copy(update={"inputs": encode(enriched)})
    for name, req in cases.items():
        req = req.model_copy(
            update={
                "model": PROFILE,
                "resolution": Resolution(id=uuid4(), engineering=name in {"patch", "localisation"}),
            }
        )
        original = orchestration.product_tools
        with monkeypatch.context() as patch:
            patch.setattr(orchestration, "product_tools", lambda data: data)
            assert (await provider.generate(req)).error == "measured"
        assert orchestration.product_tools is original
        assert (await provider.generate(req)).error == "measured"
        previous, current = captured[-2:]
        assert current["bytes"] <= previous["bytes"]
        print("ENVELOPE", name, previous["bytes"], previous["input"], json.dumps(current))
    packet = dict(
        candidate_digest="e" * 64,
        diff="".join(
            f"--- a/{path}.py\n+++ b/{path}.py\n@@ -1,24 +1,24 @@\n"
            + "".join(
                f"-    field_{n} = payload.get('item_{n}')\n+    field_{n} = normalized.get('item_{n}')\n"
                for n in range(24)
            )
            for path in ("adapter", "presentation")
        ),
        checks={"regressions": [], "status": "passed"},
        verification=str(uuid4()),
        evidence={
            str(uuid4()): "Observed stale values for empty records",
            str(uuid4()): "Conflicting report for populated records",
        },
    )
    with pytest.raises(Failure, match="measured"):
        await independent(
            Session(SecretStr("offline"), cfg.options, Resolution(id=uuid4()), uuid4()),
            packet,
            PRIMARY,
        )
    print("ENVELOPE review", captured[-1]["bytes"], captured[-1]["input"], json.dumps(captured[-1]))
    assert len(cases) == 13 and len(captured) == 27 and scans > 0
    for row in captured[1::2] + [captured[-1]]:
        assert row["input"] + row["output"] <= row["ceiling"], row
    assert not cfg.options.ledger.exists()
