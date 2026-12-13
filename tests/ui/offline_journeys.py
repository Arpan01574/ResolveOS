"""Opt-in offline integration. Disposable services, protocol doubles and real Docker only."""

import json
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import select

from evaluation_fixtures.agent.fixture import call, classify, decision, finish
from evaluation_fixtures.agent.reviewer import check
from evaluation_fixtures.agent.runner import PERIOD, REPORT, crm_server
from evaluation_fixtures.agent.runner import database as crm_database
from evaluation_fixtures.flow.fixture import report, worker
from resolveos.agent.models import Action, Run
from resolveos.agent.routing import GUARD, PRIMARY, SAFETY, SECONDARY, Options, Task
from resolveos.engineering.models import Attempt, Verification
from resolveos.memory.manager import MemoryManager
from resolveos.sandbox import workspace
from sample_crm.collection_crm.config import Diagnostic, Runtime
from tests.agent.test_orchestration import stub
from tests.agent.test_review_bridge import GOOD
from tests.engineering.test_workflow import cause, recent
from tests.ui.offline_browser import browser, confirm
from tests.ui.test_intake_journey import setup_dispatch

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.integration


@pytest.fixture
def crm():
    with crm_database():
        yield


async def dispatch(ctx, issue, stage):
    path = issue + "/agent/runs/dispatch"
    auth = ctx.auth("admin")
    pre = (await ctx.client.get(path, headers=auth)).json()
    assert pre.get("stage") == stage, pre.get("reason")
    body = dict(binding=pre["binding"])
    reply = await ctx.client.post(path, headers=auth, json=body)
    assert reply.status_code == 202, reply.text
    assert (await ctx.client.post(path, headers=auth, json=body)).status_code == 409
    return UUID(reply.json()["id"])


async def drive(ctx, database, rid, expected):
    assert await worker(ctx, database, "RESUME").once()
    async with ctx.db() as db:
        run = await db.get(Run, rid)
        actions = list(
            await db.scalars(select(Action).where(Action.run_id == rid).order_by(Action.step))
        )
        trace = [
            (
                a.step,
                (a.decision or {}).get("action", {}).get("tool"),
                a.status,
                a.observation.get("error"),
                a.usage.get("checks", {}).get("rejection"),
            )
            for a in actions
        ]
        print("CONTROLLED_INTEGRATION", rid, run.status, trace, flush=True)
        assert run.status == expected, run.conclusion.get("reason")
    assert not await worker(ctx, database, "RESUME").once()
    return run


def proposal(data, partial):
    ref = recent(data, "hypothesis")["id"]
    fixture = "failed_patch_examples/partial.json" if partial else "reference_patches/001.json"
    patch = json.loads((ROOT / "evaluation_fixtures/crm" / fixture).read_bytes())
    return call(
        "candidate",
        hypothesis=ref,
        baseline=data["untrusted"]["engineering"]["baseline"],
        patch=patch,
        rationale="Narrow the reporting predicate",
        risk="Other reporting windows need review",
    ) | dict(evidence=[ref])


def responder(recover):
    steps = iter(
        [
            "dashboard",
            "audit",
            "archive",
            "classify",
            "finish",
            "reproduce",
            "localize",
            "inspect",
            "hypothesis",
            *(["partial", "verify", "reflect", "hypothesis"] if recover else []),
            "edit",
            "verify",
            "review",
        ]
    )

    def answer(model, text):
        if model == GUARD:
            return "0.01"
        if model == SAFETY:
            return dict(allow=True, rationale="Isolated synthetic verification")
        data = json.loads(text)
        if model == SECONDARY and "candidate_digest" in data:
            assert data["diff"] and data["evidence"] and data["checks"]
            return dict(
                candidate_digest=data["candidate_digest"],
                verification=data["verification"],
                supporting=dict.fromkeys(data["evidence"], True),
                addresses_problem=True,
                evidence_consistent=True,
                concerns=[],
                requires_more_tests=False,
                recommendation="ACCEPT",
            )
        if model == SECONDARY and "untrusted" not in data:
            if "19 units" in text:
                return GOOD | {"supporting": [], "contradictions": ["Count differs"]}
            return GOOD | {"supporting": data["decision"]["evidence"]}
        step = next(steps)
        print("decision", step, model, len(text), flush=True)
        if step in ("audit", "dashboard"):
            return call(step, **PERIOD)
        if step == "archive":
            return call("archive", query="SETTLED", policy=True)
        if step == "classify":
            return classify("BUG", "EVIDENCE_SUPPORTED")(data)
        if step == "finish":
            return finish(data)
        if step == "localize":
            return call("localize", query="collections dashboard")
        if step == "inspect":
            choices = recent(data, "localize")["observation"]["data"]["possible"]
            return call(
                "inspect_symbol",
                symbol=next(x["symbol"] for x in choices if x["symbol"].endswith(":collections")),
            )
        if step == "hypothesis":
            return cause(data)
        if step in ["partial", "edit"]:
            assert model == PRIMARY
            return proposal(data, step == "partial")
        if step == "reflect":
            failed = recent(data, "verify_candidate")
            assert "FAILED" in str(failed["observation"])
            return decision(
                "REFLECT",
                failed_action=failed["id"],
                lesson="Excluding a single state did not match the approved definition",
                alternative="Include only qualifying receipts",
            )
        return call({"verify": "verify_candidate", "review": "patch_review"}.get(step, step))

    return answer


@pytest.mark.parametrize("recover", [False, True])
async def test_engineering(ctx, database, crm, tmp_path, monkeypatch, recover):
    await exercise(ctx, database, tmp_path, monkeypatch, recover)


@pytest.mark.parametrize("choice", ["CHANGES", "DENY"])
async def test_feedback(ctx, database, crm, tmp_path, monkeypatch, choice):
    await exercise(ctx, database, tmp_path, monkeypatch, False, choice)


async def exercise(ctx, database, tmp_path, monkeypatch, recover, feedback=None):
    assert "resolveos_test_" in database and ctx.config.environment == "testing"
    store = await report(ctx, REPORT)
    path = f"{ctx.path}/{store.issue_id}"
    await MemoryManager(store).archive.load_crm("operations.md")
    before = workspace.snapshot()
    monkeypatch.setattr(workspace, "BASE", ROOT / "sample_crm")
    for cls in [Diagnostic, Runtime]:
        monkeypatch.setitem(cls.model_config, "env_file", str(ROOT / ".env.crm"))
    monkeypatch.setenv("RESOLVEOS_ENGINEERING_ORG", str(ctx.org.id))
    monkeypatch.setenv("RESOLVEOS_ENGINEERING_BASELINE", workspace.digest(before))
    monkeypatch.setenv("RESOLVEOS_GITHUB_ENABLED", "false")
    monkeypatch.setenv("RESOLVEOS_GITHUB_DRY_RUN", "true")
    monkeypatch.setenv("RESOLVEOS_FLOW_REPAIR_PROFILE", "collection_dashboard")
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path / "artifacts"))
    sends = stub(monkeypatch, responder(recover))
    async with crm_server():
        cfg = await setup_dispatch(ctx, path, tmp_path, monkeypatch)
        cfg.options = cfg.options.model_copy(update=dict(scans=64, tools=14, calls=16))
        intake = await dispatch(ctx, path, "investigation")
        handoff = await drive(ctx, database, intake, "HANDOFF_REQUIRED")
        assert handoff.disposition["committed"] and handoff.disposition["comparison"]
        cfg.options = Options.model_validate(
            cfg.options.model_dump()
            | dict(
                campaign="controlled_engineering",
                protect_repair=True,
                assessments=11 if recover else 8,
                allocations={Task.SAFETY: 11} if recover else {},
            )
        )
        monkeypatch.setenv("RESOLVEOS_FLOW_CAMPAIGN", "controlled_engineering")
        await check(cfg, ctx.org.id)
        if recover:
            from tests.engineering.test_github import BASE

            for key, value in dict(
                ENABLED="true",
                DRY_RUN="false",
                OWNER="owner",
                REPOSITORY="example",
                BASE="main",
                REVISION=BASE,
                TOKEN="dummy",
                PUBLISHER=str(store.user_id),
                ORGANIZATION=str(ctx.org.id),
            ).items():
                monkeypatch.setenv("RESOLVEOS_GITHUB_" + key, value)
        async with browser(ctx) as visit:
            page = await visit("admin", f"conversation/{store.issue_id}")
            await confirm(page, "Start engineering", reason=None)
            async with ctx.db() as db:
                specialist = await db.scalar(
                    select(Run.id).where(Run.issue_id == store.issue_id, Run.id != intake)
                )
            assert specialist
            page = await visit("admin", f"timeline/{store.issue_id}")
            await page.get_by_text("Execution timeline", exact=True).first.wait_for()
            await drive(ctx, database, specialist, "WAITING_FOR_REVIEW")
            proofs, attempts = await inspect_results(ctx, store, specialist, recover, before, sends)
            if feedback:
                await reject(ctx, store, specialist, attempts[-1], visit, feedback)
            else:
                await ownership(ctx, store, specialist, proofs, attempts, visit)


async def inspect_results(ctx, store, specialist, recover, before, sends):
    async with ctx.db() as db:
        proofs = list(
            await db.scalars(
                select(Verification)
                .where(Verification.issue_id == store.issue_id)
                .order_by(Verification.created_at)
            )
        )
        attempts = list(
            await db.scalars(
                select(Attempt).where(Attempt.issue_id == store.issue_id).order_by(Attempt.number)
            )
        )
    assert [p.status for p in proofs] == ["REPRODUCED", *(["FAILED"] if recover else []), "PASSED"]
    assert len({p.workspace for p in proofs}) == len(proofs)
    if recover:
        assert proofs[1].report["assessment"]["remaining"] == ["pending", "refunded"]
        assert attempts[0].candidate != attempts[-1].candidate
    assert proofs[-1].report["assessment"]["protected_passed"] == 8
    assert len(proofs[-1].report["assessment"]["pass_to_pass"]) == 5
    print(
        "CONTROLLED_PROOFS",
        [
            (str(p.id), str(p.workspace), p.status, p.candidate, p.report["controller"]["cleanup"])
            for p in proofs
        ],
        flush=True,
    )
    for a in attempts:
        assert workspace.digest(workspace.Workspace.load(a.workspace).files) == a.candidate
    assert workspace.snapshot() == before
    print(
        "CONTROLLED_INTEGRATION",
        store.issue_id,
        attempts[-1].candidate,
        len(sends),
        proofs[-1].report["assessment"],
    )
    return proofs, attempts


async def reject(ctx, store, rid, attempt, visit, choice):
    from resolveos.agent.intake import plan
    from resolveos.engineering.views import inspect_run
    from resolveos.flow.contracts import Settings

    root = f"{ctx.path}/{store.issue_id}"
    run = root + f"/agent/runs/{rid}"
    pending = (await inspect_run(store, rid))["pending"]
    endpoint = run + "/interrupts/" + pending["id"] + "/respond"
    reviewer = ctx.auth("engineer")
    body = dict(binding="0" * 64, response="Stale review", choice="APPROVE")
    assert (await ctx.client.post(endpoint, headers=reviewer, json=body)).status_code == 409
    page = await visit("engineer", f"engineering/{store.issue_id}?attempt=1")
    await confirm(page, "Reject" if choice == "DENY" else "Request changes")
    state = await inspect_run(store, rid)
    assert not state["pending"] and state["publication"]["status"] == choice
    assert state["attempts"][0]["candidate"] == attempt.candidate
    body["binding"] = pending["binding"]
    assert not (await ctx.client.post(endpoint, headers=reviewer, json=body)).is_success
    await page.get_by_text("Return to investigation", exact=True).first.wait_for()
    await page.get_by_text("Return to investigation", exact=True).first.click()
    await page.wait_for_url("**/conversation/**")
    assert (
        await ctx.client.post(
            root + "/messages",
            headers=reviewer,
            json={"content": "Please reassess the proposed reporting change and its coverage."},
        )
    ).is_success
    async with store.transaction("reassess") as u:
        assert (await plan(u, Settings())).stage == "investigation"
    print("CONTROLLED_FEEDBACK", store.issue_id, rid, choice, attempt.candidate)


async def ownership(ctx, store, rid, proofs, attempts, visit):
    from evaluation_fixtures.flow.fixture import command, view
    from resolveos.core.errors import Failure
    from resolveos.flow.isolated import launch
    from resolveos.memory.sources import Query

    tracking = f"tracking/{store.issue_id}"
    candidate = attempts[-1].candidate
    selected = f"engineering/{store.issue_id}?attempt={len(attempts)}"
    root = f"{ctx.path}/{store.issue_id}/agent/runs/{rid}"
    state = (await ctx.client.get(root, headers=ctx.auth("admin"))).json()
    pending = state["pending"]
    endpoint = root + "/interrupts/" + pending["id"] + "/respond"
    body = dict(binding=pending["binding"], response="Controlled review", choice="APPROVE")
    assert (
        await ctx.client.post(endpoint, headers=ctx.auth("admin"), json=body)
    ).status_code == 403
    page = await visit("engineer", f"engineering/{store.issue_id}")
    await page.get_by_text("Candidate history", exact=True).wait_for()
    if len(attempts) > 1:
        page = await visit("engineer", f"engineering/{store.issue_id}?attempt=1")
        await page.get_by_text("Still failing", exact=True).first.wait_for()
        assert await page.locator(".source-copy").text_content() == attempts[0].diff
        assert not await page.get_by_role("button", name="Approve candidate").count()
    page = await visit("engineer", selected)
    await page.get_by_text("Reviewer assessment", exact=True).first.wait_for()
    await page.get_by_text("Protected verification", exact=True).first.wait_for()
    await page.get_by_text("Unified diff", exact=True).wait_for()
    assert (await page.locator(".source-copy").text_content()) == attempts[-1].diff
    await confirm(page, "Approve candidate")
    assert not (await ctx.client.post(endpoint, headers=ctx.auth("engineer"), json=body)).is_success
    if len(attempts) > 1:
        await publication(ctx, store, rid, attempts[-1])
    page = await visit("engineer", selected)
    await page.get_by_text("Delivery and validation", exact=True).first.wait_for()
    page = await visit("admin", tracking)
    await confirm(page, "Bind delivery target")
    target = await view(store, "validation")
    assert target["definition"]["artifact"] == candidate
    with pytest.raises(Failure):
        await command(store, "close")
    delivery = await launch(store, candidate)
    print("CONTROLLED_DELIVERY", delivery, flush=True)
    assert delivery["candidate"] == candidate and delivery["cleanup"] == "clean"
    with pytest.raises(Failure):
        await launch(store, candidate)
    state = await view(store, "validation")
    assert state["measurement"]["matched"] and not state["can_close"]
    assert len(state["measurement"]["checks"]) == 8
    print("CONTROLLED_MEASUREMENT", state["measurement"], flush=True)
    with pytest.raises(Failure):
        await command(store, "validate_delivery", binding="0" * 64, outcome="PASSED")
    page = await visit("admin", tracking)
    await confirm(page, "Confirm delivery checks")
    assert (await view(store, "validation"))["request"]
    page = await visit("owner", tracking)
    await page.locator(".q-select").last.click()
    await page.get_by_role("option", name="Resolved", exact=True).click()
    await confirm(page, "Confirm validation", "Submit validation")
    from evaluation_fixtures.flow.fixture import expedite

    await expedite(store, "TRACK")
    assert await worker(ctx, ctx.config.database_url.get_secret_value(), "TRACK").once()
    validation = await view(store, "validation")
    assert validation["can_close"], validation["blocking_reasons"]
    page = await visit("admin", tracking)
    await confirm(
        page, "Close issue", reason="Controlled matching reconciliation of collections receipts"
    )
    assert (await view(store))["status"] == "CLOSED"
    future = await report(ctx, "Please investigate reconciliation of collections receipts")
    from evaluation_fixtures.flow.fixture import enroll
    from resolveos.flow.history import lookup

    await enroll(ctx, future, "admin")
    later = MemoryManager(future)
    q = Query(tier="archive", mode="lexical", query="reconciliation")

    async def lessons():
        async with future.transaction("reviewed_history") as u:
            return await lookup(u, later, q)

    assert not await lessons()
    await confirm(page, "Promote lesson", "Review promotion")
    lesson = next(r for r in (await view(store, "lessons"))["lessons"] if r["kind"] == "PROMOTED")
    assert not await lessons()
    history_page = await visit("admin", f"tracking/{future.issue_id}")
    await history_page.get_by_text("Reviewed history", exact=True).click()
    await history_page.locator(".q-select").last.click()
    await history_page.get_by_role(
        "option", name="Reviewed historical resolution", exact=False
    ).click()
    await confirm(history_page, "Authorize history")
    assert (await view(future, "history_sources"))["selected"]["document"] == UUID(
        lesson["detail"]["document"]
    )
    found = await lessons()
    assert found
    print("CONTROLLED_LESSON", future.issue_id, found[0].parent, flush=True)
    from evaluation_fixtures.agent.fixture import runtime

    def reuse(data):
        source = recent(data, "archive")
        assert str(found[0].parent) in str(source["observation"]["data"])
        return decision(
            "RESPOND",
            [source["id"]],
            destination="requester",
            next_step="Check current readings before acting on the reviewed reconciliation lesson",
        )

    rt = runtime(
        future,
        ctx.config.database_url.get_secret_value(),
        call("archive", query="reconciliation", mode="lexical"),
        reuse,
    )
    follow = await rt.start()
    assert (await rt.resume(follow))["status"] == "COMPLETED"
    print("CONTROLLED_REUSE", follow)
    page = await visit("admin", tracking)
    await confirm(page, "Reopen issue")
    assert (await view(store))["cycle"] == 2 and not await lessons()
    print("CONTROLLED_REOPENED", store.issue_id, flush=True)


async def test_product(ctx, database, tmp_path, monkeypatch):
    from evaluation_fixtures.agent.fixture import ask
    from evaluation_fixtures.flow.fixture import view
    from evaluation_fixtures.product.fixture import AI, ANSWER, propose, review, sections

    store = await report(ctx, AI)
    path = f"{ctx.path}/{store.issue_id}"
    root = path + "/agent/runs"
    monkeypatch.setattr(workspace, "BASE", ROOT / "sample_crm")
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path / "artifacts"))
    responses = iter(
        [
            "ask",
            "issue",
            "capability",
            "classify",
            "finish",
            "discover",
            "draft",
            "review",
            "revise",
            "review",
            "plan",
            "handoff",
        ]
    )

    def answer(model, text):
        if model == GUARD:
            return "0.01"
        if model == SAFETY:
            return dict(allow=True, rationale="Synthetic proposal for internal review only")
        data = json.loads(text)
        if model == SECONDARY and "untrusted" not in data:
            decision_data = data["decision"]
            refs = decision_data["evidence"]
            assert refs and set(refs) <= data["sources"].keys()
            if decision_data["action"].get("tool") in {"product_review", "ticket_plan"}:
                revision = data["untrusted_revision"]
                target = json.loads(decision_data["action"]["arguments"])
                assert revision["number"] == target["number"]
                assert revision["digest"] == target["digest"]
                assert revision["document"]["sections"]["requirements"]
                assert set(revision["sources"]) == set(revision["document"]["sources"])
                assert ANSWER in revision["sources"].values()
                return GOOD | {"supporting": dict.fromkeys(refs, True)}
            return GOOD | {"supporting": refs}
        u = data["untrusted"]
        step = next(responses)
        print("product", step, len(text), flush=True)
        if step == "ask":
            return ask("workflow", "Which task consumes time and what needs to stay unchanged?")
        if step == "issue":
            return call("issue")
        if step == "capability":
            return call("repo_search", term="/productivity/")
        if step == "classify":
            assert u["human"][0]["response"] == ANSWER
            return classify("ENHANCEMENT", "EVIDENCE_SUPPORTED")(data)
        if step == "finish":
            d = finish(data)
            d["action"]["destination"] = "product"
            return d
        if step == "discover":
            return call("repo_metadata")
        if step == "draft":
            proof = recent(data, "repo_metadata")["id"]
            return call(
                "product_edit",
                expected=0,
                reason="Compare approaches for the reporting workflow",
                sections=sections(reply, proof),
            )
        if step == "revise":
            metrics = sections(reply, "unused")["metrics"]
            metrics["effort"]["measurement_plan"] = (
                "Record preparation time for four weeks before a limited pilot. Require matched workloads for evaluation."
            )
            return call(
                "product_edit",
                expected=1,
                reason="Record pilot limits",
                sections=dict(metrics=metrics),
            )
        ref = u["recent"][-1]["id"]
        if step == "review":
            return review(data) | dict(evidence=[ref])
        if step == "plan":
            return propose(data) | dict(evidence=[ref])
        return decision(
            "HANDOFF",
            [ref],
            destination="engineering",
            next_step="Staff must confirm the ticket plan",
        )

    stub(monkeypatch, answer)
    cfg = await setup_dispatch(ctx, path, tmp_path, monkeypatch)
    # Two full revisions and their citations must pass the pinned local
    # classifier. Keep the original shared request budget for both stages.
    cfg.options = Options.model_validate(
        cfg.options.model_dump() | dict(guard_backend="local", scans=96, tools=14, calls=16)
    )
    intake = await dispatch(ctx, path, "investigation")
    assert await worker(ctx, database, "RESUME").once()
    headers = ctx.auth("admin")
    pending = (await ctx.client.get(root + "/" + str(intake), headers=headers)).json()["pending"]
    question = root + f"/{intake}/interrupts/" + pending["id"]
    binding = dict(binding=pending["binding"])
    assert (await ctx.client.post(question + "/share", headers=headers, json=binding)).is_success
    assert (
        await ctx.client.post(
            question + "/respond", headers=ctx.auth(), json=binding | dict(response=ANSWER)
        )
    ).is_success
    await drive(ctx, database, intake, "HANDOFF_REQUIRED")
    specialist = await dispatch(ctx, path, "product")
    product = path + "/product"
    assert (
        await ctx.client.post(
            product + "/authority", headers=headers, json=dict(reviewer=str(ctx.users["stake"].id))
        )
    ).is_success
    reply = (
        await ctx.client.post(
            path + "/messages", headers=ctx.auth("stake"), json=dict(content=ANSWER)
        )
    ).json()["id"]
    async with browser(ctx) as visit:
        route = f"product/{store.issue_id}"
        for number, action in [(1, "Request changes"), (2, "Approve")]:
            await drive(ctx, database, specialist, "WAITING_FOR_REVIEW")
            state = (await ctx.client.get(product, headers=headers)).json()
            assert state["number"] == number
            page = await visit("admin", route)
            await confirm(page, "Share document", "Disclose to reviewer", reason=None)
            page = await visit("stake", route)
            await confirm(
                page,
                action,
                reason="Record pilot limits"
                if number == 1
                else "Approved for a measured internal pilot",
            )
        await drive(ctx, database, specialist, "HANDOFF_REQUIRED")
        page = await visit("admin", route)
        await confirm(page, "Release tickets", "Release engineering tickets", reason=None)
        tickets = (await view(store, "tickets"))["tickets"]
        assert len(tickets) == 2 and (await view(store))["status"] != "CLOSED"
        print("CONTROLLED_PRODUCT", store.issue_id, state["digest"], len(tickets))
        page = await visit("admin", route)
        await confirm(page, "Archive approved revision", reason=None)
        from evaluation_fixtures.flow.fixture import command, enroll
        from resolveos.flow.history import lookup
        from resolveos.memory.sources import Query

        further = await report(ctx, "Can agents prefill their reports?")
        await enroll(ctx, further, "admin")
        history = (await view(further, "history_sources"))["available"]
        doc = next(item["document"] for item in history if item["source"] == store.issue_id)
        await command(further, "use_history", source=store.issue_id, document=doc)

        async def find():
            async with further.transaction("reviewed_product") as u:
                return await lookup(
                    u,
                    MemoryManager(further),
                    Query(tier="archive", query="prefill", mode="lexical"),
                )

        assert (await find())[0].parent == doc
        from evaluation_fixtures.agent.fixture import runtime

        def consult(data):
            hit = recent(data, "archive")
            assert str(doc) in str(hit["observation"]["data"])
            return decision(
                "RESPOND",
                [hit["id"]],
                destination="requester",
                next_step="Check the reviewed prefill pilot against current needs",
            )

        rt = runtime(further, database, call("archive", query="prefill", mode="lexical"), consult)
        follow = await rt.start()
        assert (await rt.resume(follow))["status"] == "COMPLETED"
        print("CONTROLLED_PRD", doc, further.issue_id, follow)
        assert (
            await ctx.client.post(product + "/authority", headers=headers, json=dict(reviewer=None))
        ).is_success
        assert not await find()
        page = await visit("admin", "evaluations")
        await page.get_by_text("Current provider readiness", exact=True).wait_for()


async def test_policy_and_conflict(ctx, database, crm):
    from unittest.mock import patch

    from evaluation_fixtures.agent.fixture import runtime
    from evaluation_fixtures.agent.runner import APPROVED, CHECK, OP, POLICY, SUPPORTED
    from evaluation_fixtures.product.fixture import (
        ALL,
        ASSIGNED,
        Case,
        position,
        propose,
        review,
        sections,
    )
    from resolveos.product.contracts import Assignment
    from resolveos.product.revisions import appoint
    from sample_crm.collection_crm import dialer

    store = await report(ctx, POLICY)

    def outcome(data):
        return decision(
            "RESPOND",
            [recent(data, "eligibility")["id"]],
            destination="requester",
            next_step="Explain policy limits using the recorded preview",
        )

    async def evaluate(label, reason):
        rt = runtime(store, database, APPROVED, CHECK, classify(label, SUPPORTED, reason), outcome)
        rid = await rt.start()
        result = await rt.resume(rid)
        assert result["status"] == "COMPLETED", result.get("conclusion")
        async with ctx.db() as db:
            state = (await db.get(Run, rid)).disposition
        assert state["committed"] and state["label"] == label
        print("CONTROLLED_POLICY", store.issue_id, rid, label)
        return state

    async with crm_server():
        await evaluate(OP, "INTENTIONAL_POLICY_RESTRICTION")
        real = dialer.evaluate

        def opposite(p, t):
            preview = real(p, t)
            return preview | {"allowed": not preview["allowed"], "reason": "COUNTERFACTUAL"}

        with patch.object(dialer, "evaluate", opposite):
            assert (await evaluate("BUG", "POLICY_MISMATCH"))["previous"] == OP

    # The stakeholders propose a new reporting feature for the affected agents.
    rt = runtime(
        store,
        database,
        call("issue"),
        call("repo_search", term="download"),
        classify("NEW_FEATURE", SUPPORTED),
        lambda d: finish(d) | dict(action=finish(d)["action"] | dict(destination="product")),
    )
    c = Case(ctx, database, store.issue_id, None, rt)
    await c.message("owner", "Separately we need agent download access to review these reports.")
    first = await c.message("stake", ALL)
    second = await c.message("admin", ASSIGNED)
    rid = await rt.start()
    assert (await rt.resume(rid))["status"] == "HANDOFF_REQUIRED"

    def draft(data):
        contents = sections(second, recent(data, "repo_metadata")["id"], download=True)
        contents["requirements"]["report"].update(
            statement=ALL, access="expanded", sources=[first, second]
        )
        return call(
            "product_edit",
            expected=0,
            reason="Map conflicting access requirements",
            sections=contents,
            positions=[position(first, "expanded"), position(second)],
        )

    rt = c.worker(call("repo_metadata"), draft, review, finish)
    c.run = await rt.start(product=True)
    await appoint(store, Assignment(reviewer=ctx.users["admin"].id))
    await rt.resume(c.run)
    state = await c.view()
    assert "resolve_conflicts" in state["blockers"] and not (await c.view("approvals"))["reviews"]
    pair = (await c.view("conflicts"))["conflicts"][0]
    assert len({p["actor"] for p in pair["positions"]}) == 2
    async with browser(ctx) as visit:
        page = await visit("admin", f"product/{store.issue_id}")
        await page.get_by_text(ASSIGNED, exact=True).first.wait_for()
        index = next(n for n, p in enumerate(pair["positions"]) if p["message"] == second)
        await page.get_by_role("button", name="Choose this position").nth(index).click()
        await page.locator(".q-dialog input").fill("Preserve assignments and restrict export scope")
        async with page.expect_navigation(wait_until="domcontentloaded"):
            await page.get_by_role("button", name="Create revision").click()
        assert (await c.view())["number"] == 2
        assert (await c.view("requirement", number=1, key="report"))["requirement"][
            "access"
        ] == "expanded"
        assert (await c.view("requirement", key="report"))["requirement"][
            "access"
        ] == "assigned_only"
        revised = c.worker(review, propose, finish)
        c.run = await revised.start(product=True)
        assert (await revised.resume(c.run))["status"] == "WAITING_FOR_REVIEW"
        page = await visit("admin", f"product/{store.issue_id}")
        await confirm(page, "Approve")
        assert (await revised.resume(c.run))["status"] == "HANDOFF_REQUIRED"
        page = await visit("admin", f"product/{store.issue_id}")
        await confirm(page, "Release tickets", "Release engineering tickets", reason=None)
        tickets = (await c.view("tickets"))["tickets"]
        assert len(tickets) == 2 and ALL not in str(tickets)
        print("CONTROLLED_CONFLICT", store.issue_id, c.run, pair["id"], len(tickets))


async def publication(ctx, store, rid, attempt):
    from unittest.mock import patch

    from sqlalchemy import update

    from resolveos.core.errors import Failure
    from resolveos.engineering.publication import publish
    from resolveos.engineering.target import destination
    from resolveos.persistence.models import Membership
    from tests.engineering.test_github import transport

    cfg = destination()
    ws = workspace.Workspace.load(attempt.workspace)
    changed = [k for k in ws.files if ws.files[k] != ws.baseline[k]]
    client, state, _ = transport(
        cfg, ws, cfg.target(ctx.org.id, store.issue_id, attempt.id), changed[0]
    )
    state["lost"] = True

    async def membership(enabled):
        async with ctx.db.begin() as db:
            await db.execute(
                update(Membership)
                .where(
                    Membership.organization_id == ctx.org.id,
                    Membership.user_id == ctx.users["engineer"].id,
                )
                .values(is_active=enabled)
            )

    with patch("resolveos.engineering.publication.GitHub", return_value=client):
        await membership(False)
        with pytest.raises(Failure, match="independent_human_required"):
            await publish(store, rid)
        assert not state["writes"]
        await membership(True)
        assert (await publish(store, rid))["status"] == "UNKNOWN_OUTCOME"
        for _ in range(2):
            assert (await publish(store, rid))["status"] == "PUBLISHED"
        assert state["writes"] == ["git/trees", "git/commits", "git/refs", "pulls"]
        assert (await publish(store, rid, poll=True))["pull"]["checks"][0][
            "conclusion"
        ] == "success"
        print("CONTROLLED_DRAFT", store.issue_id, attempt.candidate, len(state["writes"]))
