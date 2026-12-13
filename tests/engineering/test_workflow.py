"""Scripted decisions and synthetic transport exercise contracts only."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import select

from evaluation_fixtures.agent.fixture import call, decision, escalate, runtime
from resolveos.agent.contracts import Answer, Limits
from resolveos.agent.gateway import Reply
from resolveos.agent.routing import SAFETY, SECONDARY
from resolveos.core.errors import Failure
from resolveos.engineering.contracts import Objective
from resolveos.engineering.index import symbols
from resolveos.engineering.models import Publication, Verification
from resolveos.engineering.review import fingerprint
from resolveos.sandbox import controller
from resolveos.sandbox.profiles import IMAGES, REGRESSION, SUITES
from resolveos.sandbox.workspace import Workspace, atomic, digest, snapshot

pytestmark = pytest.mark.integration
DASH = Objective(
    profile="collection_dashboard",
    scope="Synthetic collections",
    observed="Totals include unrelated transactions",
    expected="Count eligible receipts only",
)
BOUNDARY = Objective(
    profile="date_boundary",
    scope="Synthetic report end",
    observed="Extra day included",
    expected="Exclude the upper boundary",
)


def simulate(monkeypatch):
    launched = []

    def run(wid, suite, timeout, *, operation, expected):
        launched.append(operation)
        ws = Workspace.load(wid)
        assert digest(ws.files) == expected
        folder = ws.folder / str(operation)
        folder.mkdir()
        bad = (
            set(SUITES[suite]) - set(REGRESSION)
            if not ws.patch_id
            else {"pending", "refunded"}
            if "!=\u0027FAILED" in ws.diff()
            else set()
        )
        checks = {k: k not in bad for k in SUITES[suite]}
        r = controller.Result(
            execution_id=operation,
            workspace_id=wid,
            issue_id=ws.issue_id,
            baseline_digest=digest(ws.baseline),
            candidate_digest=expected,
            patch_id=ws.patch_id,
            suite=suite,
            status="FAILED" if bad else "PASSED",
            container_exit_code=int(bool(bad)),
            checks=checks,
            cleanup="clean",
            tests_passed=sum(checks.values()),
            tests_failed=len(bad),
            artifacts=["patch.diff", "stdout.log", "stderr.log"],
            images={k: "sha256:" + "a" * 64 for k in IMAGES},
        )
        r.finished_at = datetime.now(UTC)
        atomic(folder / "stdout.log", json.dumps(checks))
        atomic(
            folder / "stderr.log",
            "reports=" + json.dumps({k: [7, 1] for k in set(checks) - set(REGRESSION)}),
        )
        atomic(folder / "patch.diff", ws.diff())
        r.persist(folder)
        return r

    monkeypatch.setattr(controller, "run", run)
    return launched


def source(spec):
    return next(
        s
        for s in symbols(snapshot())
        if s.name == ("period" if spec == BOUNDARY else "collections")
    )


def recent(data, name):
    return next(
        x
        for x in reversed(data["untrusted"]["recent"])
        if x["decision"]["action"].get("tool") == name
    )


def cause(data):
    ref = recent(data, "inspect_symbol")
    row = ref["observation"]["data"]
    return call(
        "hypothesis",
        symbol=row["symbol"],
        line=row["start"],
        uncertainty="Check other windows",
        contrary=[],
        reproduction="Compare the selected report",
        cause="Inconsistent report filter"
        if not data["untrusted"]["budget"]["used"]["attempts"]
        else "The filter omits multiple transaction states",
    ) | dict(evidence=[ref["id"]])


def edit(example):
    def propose(data):
        ref = recent(data, "hypothesis")["id"]
        change = json.loads((Path("evaluation_fixtures/crm") / example).read_text())
        return call(
            "candidate",
            hypothesis=ref,
            baseline=data["untrusted"]["engineering"]["baseline"],
            patch=change,
            rationale="Narrow the reporting predicate",
            risk="Other time windows may differ",
        ) | dict(evidence=[ref])

    return propose


def review(data):
    packet = data["untrusted"]["review_packet"]
    return Reply(
        text=json.dumps(call("patch_review")),
        checks=dict(
            safety_by=SAFETY,
            reviewer=SECONDARY,
            packet=fingerprint(packet),
            patch_review=dict(
                candidate_digest=packet["candidate_digest"],
                verification=packet["verification"],
                supporting={f"s{n + 1}": True for n in range(len(packet["evidence"]))},
                addresses_problem=True,
                evidence_consistent=True,
                concerns=[],
                requires_more_tests=False,
                recommendation="ACCEPT",
            ),
        ),
    )


def scenario(spec=DASH):
    return [
        call("reproduce"),
        call("inspect_symbol", symbol=source(spec).ref),
        cause,
        edit("reference_patches/002.json" if spec == BOUNDARY else "reference_patches/001.json"),
        call("verify_candidate"),
        review,
    ]


async def pending(store, database, spec=DASH):
    rt = runtime(store, database, *scenario(spec))
    rid = await rt.start(engineering=spec)
    result = await rt.resume(rid)
    assert result["status"] == "WAITING_FOR_REVIEW", [
        (e["kind"], e["detail"].get("reason")) for e in await rt.events(rid)
    ]
    p = result["pending"]
    return (
        rt,
        rid,
        UUID(p["id"]),
        Answer(choice="APPROVE", binding=p["binding"], response="Open a review only"),
    )


@pytest.mark.parametrize("spec", [DASH, BOUNDARY])
async def test_review(enrolled, stores, database, monkeypatch, spec):
    launched = simulate(monkeypatch)
    rt, rid, iid, answer = await pending(enrolled, database, spec)
    assert len(launched) == len(set(launched)) == 2
    for role in ("owner", "outside", "stake"):
        with pytest.raises(Failure):
            await runtime(stores(role), database).respond(rid, iid, answer)
    with pytest.raises(Failure):
        await rt.respond(rid, iid, answer.model_copy(update=dict(binding="0" * 64)))
    await runtime(stores("engineer"), database).respond(rid, iid, answer)
    assert (await rt.inspect(rid))["conclusion"]["choice"] == "APPROVE"
    from resolveos.memory.manager import Lesson, MemoryManager
    from resolveos.memory.sources import Query

    technical = MemoryManager(stores("engineer"))
    for query in [str(iid), "Protected execution"]:
        q = Query(mode="exact", source="evidence", query=query)
        hits = (await technical.search(q)).hits
        assert hits
        assert not (await MemoryManager(stores("owner")).search(q)).hits
    with pytest.raises(Failure, match="audit_private"):
        await technical.propose_lesson(
            Lesson(category="execution", evidence_id=hits[0].id, takeaway="Keep private")
        )
    with pytest.raises(Failure):
        await rt.respond(rid, iid, answer)
    async with enrolled.sessions() as db:
        p = await db.scalar(select(Publication).where(Publication.interrupt_id == iid))
        assert p.status == "APPROVE" and p.target["mode"] == "preview"
        assert p.review["material"]["packet"]["diff"]
        assert "merge" in p.review["material"]["preview"]["body"]


async def test_stale_receipt(enrolled, database, monkeypatch):
    simulate(monkeypatch)
    rt, rid, iid, answer = await pending(enrolled, database)
    async with enrolled.sessions() as db:
        proof = await db.scalar(
            select(Verification).where(
                Verification.issue_id == enrolled.issue_id, Verification.status == "PASSED"
            )
        )
    atomic(Workspace.load(proof.workspace).folder / str(proof.id) / "stdout.log", "{}")
    await rt.respond(rid, iid, answer)
    assert (await rt.inspect(rid))["status"] == "ESCALATED"


def alternative():
    return [
        *scenario()[:3],
        edit("failed_patch_examples/partial.json"),
        call("verify_candidate"),
        lambda d: decision(
            "REFLECT",
            failed_action=recent(d, "verify_candidate")["id"],
            lesson="Only one payment state was excluded",
            alternative="Use the qualifying population",
        ),
        *scenario()[1:],
    ]


async def test_clean_alternative(enrolled, database, monkeypatch):
    before = snapshot()
    launched = simulate(monkeypatch)
    rt = runtime(enrolled, database, *alternative())
    rid = await rt.start(engineering=DASH, limits=Limits(calls=14, tools=12))
    result = await rt.resume(rid)
    assert result["status"] == "WAITING_FOR_REVIEW", result
    assert result["spend"]["reflections"] == 1 and len(launched) == 3
    async with enrolled.sessions() as db:
        rows = list(
            await db.scalars(
                select(Verification)
                .where(Verification.issue_id == enrolled.issue_id)
                .order_by(Verification.created_at)
            )
        )
    assert [x.status for x in rows] == ["REPRODUCED", "FAILED", "PASSED"]
    assert rows[1].report["assessment"]["remaining"] == ["pending", "refunded"]
    assert len({x.workspace for x in rows}) == 3
    assert all(Workspace.load(x.workspace).baseline == before for x in rows)
    assert before == snapshot()


async def test_permission(stores, enrolled, monkeypatch, database):
    for role in ("owner", "stake", "outside"):
        with pytest.raises(Failure):
            await runtime(stores(role), database).start(engineering=DASH)
    monkeypatch.delenv("RESOLVEOS_ENGINEERING_ORG")
    with pytest.raises(Failure):
        await runtime(enrolled, database).start(engineering=DASH)


async def test_infrastructure(enrolled, monkeypatch, database):
    monkeypatch.setattr("resolveos.sandbox.docker.shutil.which", lambda cmd: None)
    rt = runtime(enrolled, database, call("reproduce"))
    result = await rt.resume(await rt.start(engineering=DASH))
    assert (
        result["conclusion"]["reason"] == "INFRASTRUCTURE_ERROR"
        and result["spend"]["attempts"] == 0
    )


@pytest.mark.parametrize("completed", [True, False])
async def test_crash(enrolled, database, monkeypatch, completed):
    calls = simulate(monkeypatch)
    rt = runtime(enrolled, database, call("reproduce"), escalate())
    rid = await rt.start(engineering=DASH)
    await rt.decide(rid, 1)
    assert await rt.reserve_or_execute(rid, 1) is False
    if completed:
        job = (await rt.events(rid))[-1]["detail"]
        controller.run(
            UUID(job["workspace"]),
            DASH.profile,
            job["timeout"],
            operation=UUID(job["operation"]),
            expected=job["candidate"],
        )
    await rt.execute(rid, 1)
    assert len(calls) == int(completed)
    result = await rt.inspect(rid)
    assert result["status"] == ("RUNNING" if completed else "HANDOFF_REQUIRED")
    if not completed:
        assert result["conclusion"]["reason"] == "UNKNOWN_OUTCOME"
