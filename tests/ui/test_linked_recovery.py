"""Disposable storage only. Verify owner confirmation, data freshness and no verdict transfer."""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from evaluation_fixtures.agent.fixture import runtime
from evaluation_fixtures.flow.fixture import enroll
from resolveos.agent.contracts import Call, Decision
from resolveos.agent.intake import plan, stamp
from resolveos.agent.models import Action, Progress
from resolveos.agent.recovery import rechecked
from resolveos.agent.routing import PRIMARY, PROFILE, SECONDARY
from resolveos.agent.service import bound, end, get_run, now
from resolveos.core.errors import Failure
from resolveos.flow.contracts import Settings
from resolveos.memory.contracts import digest
from resolveos.memory.store import Store
from tests.agent.test_orchestration import config


def test_observation_only_ignores_valid_transport_ids():
    from resolveos.agent.recovery import same_observation

    before = dict(request_id=str(uuid4()), status=200, scope={"period": "a"}, data={"count": 1})
    after = before | {"request_id": str(uuid4())}
    assert same_observation(before, after)
    for delta in (
        {"status": 403},
        {"request_id": "fake"},
        {"data": {"count": True}},
        {"scope": {"period": "b"}},
        {"extra": 1},
    ):
        assert not same_observation(before, after | delta)
    assert not same_observation(before, {k: v for k, v in after.items() if k != "request_id"})


@pytest.mark.integration
@pytest.mark.parametrize("case", ["unchanged", "changed", "tampered", "missing_receipt", "daily"])
async def test_linked_recheck_never_copies_a_verdict(
    ctx, database, issue, tmp_path, monkeypatch, case
):
    actor = ctx.users["admin"].id
    store = Store(ctx.db, ctx.org.id, actor, UUID(issue.rsplit("/", 1)[1]))
    await enroll(ctx, store, "admin")
    a = runtime(store, database)
    old = Settings(campaign="earlier")
    async with store.transaction("test") as u:
        if case == "daily":
            with pytest.raises(Failure, match="review_outcome"):
                await plan(u, Settings(campaign="earlier", daily_retry_run=uuid4()))
        first = await plan(u, old)
    rid = await a.create(PROFILE, a.config.limits(), dispatch=first, campaign=old.campaign)
    proposal = Decision(
        summary="Read totals",
        evidence=[],
        action=Call(kind="CALL_TOOL", tool="dashboard", arguments="{}", expected="Totals"),
    )
    async with store.transaction("test", write=True) as u:
        previous = await get_run(u, rid)
        values = dict(
            run_id=rid,
            source_version=first.version,
            memory_version=await u.version(),
            finished=now(),
        )
        checks = dict(guard="passed", digest=digest(proposal.model_dump_json()), proposer=PRIMARY)
        if case == "tampered":
            checks["digest"] = "edited"
        source = await u.insert(
            Action(
                **u.keys,
                **values,
                step=1,
                status="SUCCEEDED",
                decision=proposal.model_dump(mode="json"),
                observation={"data": {"count": 3}},
                usage={"checks": checks},
            )
        )
        receipt = dict(task="verification", model=SECONDARY, outcome="json_validate_failed")
        await u.insert(
            Action(
                **u.keys,
                **values,
                step=2,
                status="FAILED",
                decision=None,
                usage={"invocations": [] if case == "missing_receipt" else [receipt]},
            )
        )
        await end(u, previous, "ESCALATED", "json_validate_failed")

    async with store.transaction("check") as u:
        for wrong in [None, uuid4()]:
            with pytest.raises(Failure, match="review_outcome"):
                await plan(u, Settings(campaign="earlier", recovery_run=wrong))
        with pytest.raises(Failure, match="review_outcome"):
            await plan(u, Settings(campaign="wrong", recovery_run=rid))

    monkeypatch.setenv("RESOLVEOS_FLOW_CAMPAIGN", "earlier")
    monkeypatch.setenv("RESOLVEOS_FLOW_RECOVERY_RUN", str(rid))
    async with store.transaction("check") as u:
        selection = await plan(u, Settings())
        assert selection.stage == "recovery" and selection.prior == rid
    new = await a.create(PROFILE, a.config.limits(), dispatch=selection, campaign="earlier")
    cfg = config(
        tmp_path,
        store.organization_id,
        campaign="earlier",
        repair_campaign="next",
        recovery_stop=30,
    )
    monkeypatch.chdir(tmp_path)
    ledger = tmp_path / ".resolve_cache" / "groq.sqlite3"
    ledger.parent.mkdir()
    ledger.touch()
    cfg.options = cfg.options.model_copy(update={"ledger": ledger})
    monkeypatch.setenv("RESOLVEOS_FLOW_RESUME", "true")
    monkeypatch.setenv("RESOLVEOS_FLOW_INVESTIGATION_ISSUE", str(store.issue_id))
    monkeypatch.setenv("RESOLVEOS_FLOW_TIMEOUT", "720")
    requests = []

    async def crm(name, args):
        requests.append(name)
        return {"count": 4 if case == "changed" else 3}

    monkeypatch.setattr("resolveos.agent.tools.crm", crm)
    async with store.transaction("check", write=True) as u:
        r = await get_run(u, new)
        assert (await stamp(u, new)).detail["prior"] == str(rid)
        c = await bound(u, r, cfg.crm_organization)
        if case in {"unchanged", "daily"}:
            for first_time in [True, False]:
                assert [row.id for row in await rechecked(u, r, c, cfg, first=first_time)] == [
                    source.id
                ]
            assert r.spend["tools"] == 1 and len(requests) == 1
            assert await u.db.scalar(
                select(Progress.id).where(
                    Progress.run_id == new, Progress.kind == "EVIDENCE_RECHECKED"
                )
            )
        else:
            with pytest.raises(
                Failure,
                match={
                    "changed": "changed_evidence",
                    "tampered": "assessment_required",
                    "missing_receipt": "missing_verifier_receipt",
                }[case],
            ):
                await rechecked(u, r, c, cfg, first=True)
            assert len(requests) == int(case == "changed")
        assert not r.disposition and (await get_run(u, rid)).status == "ESCALATED"
        if case == "changed":
            await end(u, r, "ESCALATED", "changed_evidence")
            with pytest.raises(Failure, match="review_outcome"):
                await plan(u, Settings())
            again = await plan(u, Settings(recheck_run=new))
            assert again.prior == rid and again.retry_of == new
        if case == "daily":
            await u.insert(
                Action(
                    **u.keys,
                    run_id=new,
                    step=1,
                    status="FAILED",
                    decision=None,
                    source_version=first.version,
                    memory_version=await u.version(),
                    usage={},
                    finished=now(),
                )
            )
            await end(u, r, "BUDGET_EXHAUSTED", "daily_exhausted")
            for refused in (
                Settings(),
                Settings(daily_retry_run=uuid4()),
                Settings(daily_retry_run=new, recovery_run=uuid4()),
                Settings(daily_retry_run=new, campaign="wrong"),
                Settings(daily_retry_run=new, recheck_run=uuid4()),
            ):
                with pytest.raises(Failure, match="review_outcome"):
                    await plan(u, refused)
            retry = await plan(u, Settings(daily_retry_run=new))
            assert retry.daily_retry and retry.retry_of == new and retry.prior == rid
            assert retry.binding(u, cfg) != selection.binding(u, cfg)
            assert r.status == "BUDGET_EXHAUSTED" and not r.disposition
            with pytest.raises(Failure, match="review_outcome"):
                await plan(u, Settings(recheck_run=new))
