"""Real product approvals, work release and scheduler behavior with scripted decisions."""

import pytest
from sqlalchemy import select, update

from evaluation_fixtures.agent.fixture import Script, finish
from evaluation_fixtures.flow.fixture import (
    command,
    delivery,
    enroll,
    expedite,
    report,
    view,
    worker,
)
from evaluation_fixtures.product.fixture import drive, propose, ready, start, target
from resolveos.core.errors import Failure
from resolveos.flow.models import Notice
from resolveos.flow.queue import claim
from resolveos.persistence.models import Membership
from resolveos.product.contracts import Release
from resolveos.product.tickets import release

pytestmark = pytest.mark.integration


async def released(ctx, database):
    c = await start(ctx, database)
    await ready(c)
    assert (await c.decide()).status_code == 200
    await drive(c, propose, finish)
    ids = await release(
        c.store(),
        Release(**target(await c.view()), plan=(await c.view("plans"))["plans"][0]["plan"]),
    )
    admin = c.store("admin")
    assert (await view(admin))["status"] == "NEW"
    await enroll(ctx, admin)
    assert await worker(ctx, database).once()
    assert (await view(admin))["status"] == "IN_PROGRESS", await view(admin, "jobs")
    return c, admin, ids


async def test_persistent_work_and_dependencies(ctx, database):
    c, admin, ids = await released(ctx, database)
    rows = (await view(admin, "tickets"))["tickets"]
    assert len(rows) == 2
    prerequisite = ids["build"]
    dependent = next(t for t in ids.values() if t != prerequisite)
    assert any(t["requires"] == [str(prerequisite)] and t["status"] == "BLOCKED" for t in rows)
    for ticket in ids.values():
        await command(admin, "assign", ticket=ticket, expected=1, owner=ctx.users["engineer"].id)
    await expedite(admin, "TRACK")
    assert await worker(ctx, database).once()

    def deps(rows):
        return [b for b in rows["blockers"] if b["category"] == "TICKET_DEPENDENCY"]

    pending = deps(await view(admin, "blockers"))
    assert len(pending) == 1 and pending[0]["responsible"] == ctx.users["engineer"].id
    async with ctx.db() as db:
        records = list(await db.scalars(select(Notice).where(Notice.issue_id == c.issue)))
        assert any(
            n.category == "TICKET_DEPENDENCY" and n.recipient == ctx.users["engineer"].id
            for n in records
        )
        assert any(
            n.category == "IN_PROGRESS" and n.recipient == ctx.users["owner"].id for n in records
        )
    with pytest.raises(Failure, match="ticket_blocked"):
        await command(c.store(), "begin", ticket=dependent, expected=2)
    with pytest.raises(Failure):
        await command(c.store("owner"), "complete", ticket=prerequisite, expected=2)
    with pytest.raises(Failure, match="invalid_ticket_transition"):
        await command(c.store(), "complete", ticket=prerequisite, expected=2)
    other = await report(ctx)
    await enroll(ctx, other)
    with pytest.raises(Failure, match="not_found"):
        await command(other, "begin", ticket=prerequisite, expected=2)
    for ticket in (prerequisite, dependent):
        for version, action in enumerate(["begin", "review", "complete"], 2):
            await command(
                c.store(),
                action,
                "Synthetic signed-off exercise report",
                ticket=ticket,
                expected=version,
            )
        assert deps(await view(admin, "blockers"))[0]["resolved"]
        with pytest.raises(Failure, match="stale_ticket"):
            await command(c.store(), "complete", ticket=ticket, expected=4)
    assert (await view(admin))["status"] == "IN_PROGRESS"
    with pytest.raises(Failure, match="product_target_required"):
        await delivery(admin)
    binding, receipt = await delivery(admin, "PRODUCT")
    with pytest.raises(Failure, match="coverage_required"):
        await command(admin, "validate", binding=binding, checks={})
    gate = await view(admin, "validation")
    assert not gate["can_close"] and list(gate["definition"]["criteria"]) == ["report.visible"]
    from datetime import UTC, datetime, timedelta

    key = next(iter(gate["definition"]["metrics"]))
    evidence = await command(admin, "attest", purpose="report.visible", **receipt)
    observed = await command(admin, "attest", purpose="metric." + key, **receipt)
    now = datetime.now(UTC)
    with pytest.raises(Failure, match="measurement_pending"):
        await command(
            admin,
            "validate",
            binding=binding,
            checks={
                "report.visible": dict(outcome="PASSED", method="Synthetic inspection", **evidence)
            },
            measures={
                key: dict(
                    observed=1.0,
                    unit="seconds",
                    population="all agents",
                    start=now,
                    end=now + timedelta(days=1),
                    comparison="Proposed equal workload",
                    limitation="No actual time window",
                    met=True,
                    **observed,
                )
            },
        )
    await command(admin, "restart", ticket=prerequisite, expected=5)
    with pytest.raises(Failure, match="unfinished_tickets"):
        await command(admin, "attest", purpose="visible", **receipt)


async def reminders(ctx, issue):
    async with ctx.db() as db:
        return list(
            await db.scalars(
                select(Notice).where(Notice.issue_id == issue, Notice.category == "FOLLOW_UP")
            )
        )


async def test_approval_reminder_and_exact_resume(ctx, database):
    c = await start(ctx, database)
    p = await ready(c)
    admin = c.store("admin")
    await enroll(ctx, admin)
    assert await worker(ctx, database, reminder=1).once()
    assert (await view(admin))["status"] == "AWAITING_APPROVAL", await view(admin, "jobs")
    assert not await reminders(ctx, c.issue)
    scheduled = (await view(admin, "followups"))["followups"]
    assert (
        len(scheduled) == 1
        and 0.5 < (scheduled[0]["due"] - scheduled[0]["created_at"]).total_seconds() <= 1.1
    )
    await expedite(admin, "REMIND")
    w = worker(ctx, database, "REMIND")
    lease = await claim(ctx.db, ctx.org.id, w.cfg)
    await w.execute(lease)
    await w.execute(lease)
    notices = await reminders(ctx, c.issue)
    assert len(notices) == 1 and notices[0].recipient == ctx.users["admin"].id
    assert (await c.decide(pending=p | {"binding": "f" * 64})).status_code == 409
    for _ in range(2):
        r = await c.decide(pending=p)
        assert r.status_code == 200, r.text
    await expedite(admin, "REMIND")
    assert await w.once()
    assert len(await reminders(ctx, c.issue)) == 1
    script = Script(propose, finish)
    assert await worker(ctx, database, "RESUME", provider=script).once()
    jobs = (await view(admin, "jobs"))["jobs"]
    assert [j["state"] for j in jobs if j["kind"] == "RESUME"] == ["SUCCEEDED"], jobs
    assert len((await c.view("plans"))["plans"]) == 1
    assert not (await c.view("tickets"))["tickets"]


async def test_revoked_reviewer_and_obsolete_reminder(ctx, database):
    c = await start(ctx, database, reviewer="stake")
    pending = await ready(c)
    admin = c.store("admin")
    await enroll(ctx, admin)
    assert await worker(ctx, database).once()
    async with ctx.db.begin() as db:
        await db.execute(
            update(Membership)
            .where(Membership.user_id == ctx.users["stake"].id)
            .values(is_active=False)
        )
    await expedite(admin, "REMIND")
    assert await worker(ctx, database, "REMIND").once()
    assert not await reminders(ctx, c.issue)
    assert (await c.decide(role="stake", pending=pending)).status_code in (403, 404)
    assert any(
        b["category"] == "PERMISSION_REQUIRED" and not b["resolved"]
        for b in (await view(admin, "blockers"))["blockers"]
    )


async def test_disabled_reasoning_keeps_tracking(ctx, database):
    c = await start(ctx, database)
    p = await ready(c)
    admin = c.store("admin")
    await enroll(ctx, admin)
    assert (await c.decide(pending=p)).status_code == 200
    w = worker(ctx, database, "TRACK", "RESUME")
    assert await w.once()
    for _ in range(3):
        await expedite(admin, "TRACK")
        assert await w.once()
    assert not await w.once()
    jobs = (await view(admin, "jobs"))["jobs"]
    resume = [j for j in jobs if j["kind"] == "RESUME"]
    assert len(resume) == 1 and resume[0]["state"] == "PAUSED" and resume[0]["generation"] == 1
    assert sum(j["state"] == "SUCCEEDED" for j in jobs) == 3
    assert any(
        b["category"] == "CAMPAIGN_REQUIRED" for b in (await view(admin, "blockers"))["blockers"]
    )
    assert (await view(admin))["status"] == "BLOCKED"


async def test_revised_scope_and_superseded_ticket(ctx, database):
    from evaluation_fixtures.agent.fixture import call
    from evaluation_fixtures.product.fixture import review

    c, admin, ids = await released(ctx, database)
    row = await c.view("document")
    changed = await c.message(
        "stake", "Require a visible confirmation before saving assigned fields."
    )
    reqs = row["document"]["sections"]["requirements"]
    reqs["report"]["sources"].append(changed)
    reqs["report"]["criteria"]["visible"]["then"] = "Ask before saving assigned fields"
    c.run = await c.agent.start(product=True)
    await drive(
        c,
        call(
            "product_edit", expected=1, reason="Changed workflow", sections={"requirements": reqs}
        ),
        review,
    )
    assert (await c.decide()).status_code == 200
    assert await worker(ctx, database).once()
    assert any(b["category"] == "RECONCILE" for b in (await view(admin, "blockers"))["blockers"])
    with pytest.raises(Failure, match="obsolete_ticket"):
        await command(admin, "begin", ticket=ids["build"], expected=1)
    await command(admin, "supersede", ticket=ids["build"], expected=1)
    previous = await c.view("tickets", number=1)
    assert any(t["reported"] == "SUPERSEDED" for t in previous["tickets"])
    assert not (await view(admin, "validation"))["can_close"]
