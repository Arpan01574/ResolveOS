"""Native, disposable demonstration and retrieval ablation. No candidate code executes."""

import argparse
import asyncio
import json
import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from resolveos.auth.permissions import Access
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.domain.schemas import Report
from resolveos.memory.archive import Submission
from resolveos.memory.context import Window
from resolveos.memory.contracts import Capture, Proposal, Triple, digest
from resolveos.memory.embeddings import LOCAL, Unavailable
from resolveos.memory.manager import Lesson, MemoryManager
from resolveos.memory.sources import Query
from resolveos.memory.store import Store
from resolveos.persistence.models import Membership, Organization, User
from resolveos.sandbox.controller import Result, record
from resolveos.sandbox.workspace import root as artifact_root
from resolveos.services.issues import create, reply
from tests.disposable import disposable, migrate

from .metrics import CASES, EVENING, compare


def date(year):
    return datetime(year, 1, 1, tzinfo=UTC)


async def setup(factory):
    org = Organization(name="Office", slug="office-" + uuid4().hex)
    roles = [Role.REQUESTER, Role.STAKEHOLDER, Role.ENGINEER, Role.ADMIN, Role.REQUESTER]
    users = [
        User(email=uuid4().hex + "@example.org", password_hash="disabled", full_name="Fixture")
        for _ in roles
    ]
    async with factory.begin() as db:
        db.add_all([org, *users])
        await db.flush()
        actors = [Access(user.id, org.id, role) for user, role in zip(users, roles, strict=True)]
        db.add_all(
            [
                Membership(user_id=a.user_id, organization_id=a.organization_id, role=a.role)
                for a in actors
            ]
        )
        await db.flush()
        issue = await create(
            db,
            actors[0],
            Report(problem_statement="The dashboard shows incorrect totals for receipts."),
            uuid4(),
        )
    return Store(factory, org.id, actors[3].user_id, issue.id), actors


async def artifact(m):
    wid = UUID("076af0e4-c80f-4aa6-84e6-e6ccd6b159dc")
    eid = UUID("5ab62e8c-6182-44f0-a492-f31996b01444")
    if (artifact_root() / str(wid) / str(eid) / "result.json").exists():
        result = record(wid, eid)
        return "existing", await m.evidence.execution(
            wid, eid, digest(result.model_dump_json()), bind_unassigned=True
        )
    result = Result(
        workspace_id=wid,
        execution_id=eid,
        issue_id=m.store.issue_id,
        patch_id=None,
        baseline_digest="0" * 64,
        candidate_digest="0" * 64,
        started_at=date(2025),
        finished_at=date(2026),
        suite="isolation",
        status="INFRASTRUCTURE_ERROR",
        error="docker_cli_missing",
        cleanup="unneeded",
    )
    with TemporaryDirectory() as root, patch.dict(os.environ, RESOLVEOS_ARTIFACTS=root):
        folder = Path(root) / str(wid) / str(eid)
        folder.mkdir(parents=True)
        (folder / "result.json").write_text(result.model_dump_json())
        return "synthetic", await m.evidence.execution(wid, eid, digest(result.model_dump_json()))


async def denied(coro):
    try:
        await coro
    except Failure as exc:
        assert exc.status in (403, 404)
        return 1
    raise AssertionError("access granted")


class Offline:
    model = "offline"

    async def embed(self, texts):
        raise Unavailable("offline")


async def demonstrate(url, semantic):
    report = {"questions": len(CASES), "semantic": semantic}
    provider = LOCAL if semantic else Offline()
    if semantic:
        for label in ("cold_ms", "warm_ms"):
            start = perf_counter()
            v = await LOCAL.embed([EVENING])
            report[label] = round(1000 * (perf_counter() - start), 3)
            assert len(v[0]) == 384
    engine = create_async_engine(url, hide_parameters=True)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        store, actors = await setup(factory)
        m = MemoryManager(store, provider)
        await m.core.initialize()
        q = await m.core.propose(Proposal(kind="question", body="Which month?"))
        async with factory.begin() as db:
            answer = await reply(
                db, actors[0], store.issue_id, "February, for branch ledger receipts.", uuid4()
            )
        await m.core.answer(q.id, answer.id)
        await engine.dispose()
        engine = create_async_engine(url, hide_parameters=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        store = replace(store, sessions=factory)
        m = MemoryManager(store, provider)
        question = (await m.core.read()).records[-1]
        proof = await m.evidence.get(question.answer_id)
        assert (
            question.id == q.id
            and proof.reference == str(answer.id)
            and (await m.page((answer.id,)))[0].body == answer.content
        )
        report["A"] = "answer recovered after engine and service recreation"
        try:
            await m.core.propose(Proposal(kind="fact", body="stale", expected=1))
        except Failure as exc:
            assert exc.code == "stale_memory"
        else:
            raise AssertionError("stale")
        doc = await m.archive.load_crm("operations.md")
        assert (await m.archive.load_crm("operations.md")).duplicate
        await m.archive.load_crm("requests.md")
        first = await m.index()
        if semantic:
            assert first.indexed and not first.failures, first
        report["batch"] = [first.indexed, round(first.duration_ms, 2)]
        policy = await m.search(Query(query=EVENING, policy=True, limit=5))
        if semantic:
            assert policy.semantic == "complete"
            target = next(h for h in policy.hits if "19:00" in h.body)
            original = await m.archive.original(target.parent)
            assert (
                target.body in original.body
                and original.starts == date(2025)
                and original.id == doc.id
                and original.version == 1
            )
            report["B"] = {
                "rank": policy.hits.index(target) + 1,
                "version": doc.version,
                "heading": target.heading,
            }
        else:
            report["B"] = "semantic not run"
        for mode in ("exact", "lexical"):
            assert any(
                h.parent == doc.id
                for h in (await m.search(Query(query="OUTBOUND", mode=mode, policy=True))).hits
            )
        claims = []
        for actor, scope in zip(actors[:2], ["all", "assigned"], strict=True):
            other = MemoryManager(replace(store, user_id=actor.user_id), provider)
            claims.append(
                await other.core.propose(
                    Proposal(
                        kind="requirement",
                        body=f"Agents may export reports for {scope} customers",
                        triple=Triple(subject="customer_report", attribute="access", value=scope),
                    )
                )
            )
        conflict = (await m.core.read()).conflicts[0]
        assert {conflict.left_id, conflict.right_id} == {r.id for r in claims} and claims[
            0
        ].actor_id != claims[1].actor_id
        report["C"] = "one unresolved pair with distinct actors"
        async with factory.begin() as db:
            for body in [
                "Bengaluru supplied the spreadsheet",
                "The upload reported ERROR_719",
                "We use a receipt vault for paper slips",
            ] + [
                f"Shift {i} meeting and cafeteria schedule. "
                + "Discuss parking and office access. " * 5
                for i in range(24)
            ]:
                await reply(db, actors[0], store.issue_id, body, uuid4())
        h = await m.core.propose(Proposal(kind="hypothesis", body="The cache is stale"))
        await m.core.reject(h.id, "Fresh session same readings")
        observation = await m.evidence.observe(
            Capture(
                source="diagnostic",
                reference="sample.count",
                scope="synthetic fixture",
                excerpt="Synthetic settled count 12",
            )
        )
        constraint = await m.core.propose(
            Proposal(kind="constraint", body="Preserve local midnight boundaries")
        )
        await m.core.pin(constraint.id, "critical boundary")
        origin, execution = await artifact(m)
        execution_hit = (await m.search(Query(mode="exact", query=execution.reference))).hits[0]
        assert (
            execution_hit.state == execution.outcome == "INFRASTRUCTURE_ERROR"
            and "failed=0" in execution.body
            and "exit=None" in execution.body
        )
        report["E"] = [origin, execution.outcome]
        try:
            await m.core.propose(
                Proposal(kind="failed_attempt", body="Test failure", evidence_id=execution.id)
            )
        except Failure as exc:
            assert exc.code == "not_a_failed_test"
        else:
            raise AssertionError("infrastructure failure mislabeled")
        lesson = await m.propose_lesson(
            Lesson(
                evidence_id=observation.evidence_id,
                takeaway="Check the ledger date before comparing amounts",
            )
        )
        assert lesson.state == "unverified"
        await denied(
            MemoryManager(replace(store, user_id=actors[2].user_id), provider).promote(lesson.id)
        )
        promotion = await m.promote(lesson.id)
        assert promotion.candidate_id == lesson.id and promotion.issue_id == store.issue_id
        assert (await m.search(Query(query="ledger", tier="archive", mode="lexical"))).hits[
            0
        ].parent == promotion.id
        report["H"] = "private reviewed lesson retrieved"

        previous = None
        for year, body in [
            (2023, "old attendance"),
            (2024, "new attendance"),
            (2025, "proposed attendance"),
        ]:
            receipt = await m.archive.publish(
                Submission(
                    key="attendance",
                    title="Attendance",
                    category="policy",
                    body=body,
                    starts=date(year),
                    approval="approved" if year < 2025 else "draft",
                    replaces=previous if year == 2024 else None,
                )
            )
            previous = receipt.id
        for instant, version in [(date(2023), 1), (None, 2)]:
            result = await m.search(
                Query(mode="exact", query="attendance", as_of=instant, policy=True)
            )
            assert [x.version for x in result.hits] == [version]
        report["F"] = "v1 historical, v2 active, v3 draft"
        other_store, _ = await setup(factory)
        other = MemoryManager(other_store, provider)
        foreign = (await other.core.initialize()).records[0]
        async with factory.begin() as db:
            second = await create(
                db, actors[4], Report(problem_statement="private report"), uuid4()
            )
        peer = MemoryManager(replace(store, issue_id=second.id), provider)
        peer_record = (await peer.core.initialize()).records[0]
        for owner, token in [(other, "violet"), (peer, "crimson"), (m, "green")]:
            await owner.archive.publish(
                Submission(
                    key="ledger",
                    title="Ledger",
                    category="guide",
                    body=f"Receipt matching instructions {token}",
                    approval="approved",
                    starts=date(2025),
                )
            )
            status = await owner.index()
            if semantic:
                assert not status.failures and not status.more, status
        requester = MemoryManager(replace(store, user_id=actors[0].user_id), provider)
        checks = 0
        for service, r, token in [(other, foreign, "violet"), (peer, peer_record, "crimson")]:
            hidden = MemoryManager(
                replace(requester.store, issue_id=service.store.issue_id), provider
            )
            checks += await denied(requester.evidence.get(r.evidence_id))
            checks += await denied(requester.page((r.id,)))
            checks += await denied(requester.context(Window(query="receipts", requested=(r.id,))))
            checks += await denied(hidden.core.read())
            assert not (await requester.search(Query(query=token, mode="exact"))).hits
            checks += 1
        for mode in ["semantic", "hybrid"] if semantic else ["lexical"]:
            visible = await requester.search(
                Query(
                    query="Receipt matching instructions",
                    tier="archive",
                    category="guide",
                    mode=mode,
                )
            )
            assert [r.body for r in visible.hits] == ["Receipt matching instructions green"]
            checks += 1
        report["G"] = {"checks": checks, "disclosures": 0}
        start = perf_counter()
        context = await m.context(Window(query="customer export", capacity=9000, recent=25))
        elapsed = (perf_counter() - start) * 1000
        mandatory = {
            constraint.id,
            observation.id,
            claims[0].id,
            claims[1].id,
            conflict.id,
            store.issue_id,
        }
        retained = {b.ref for b in context.blocks}
        assert mandatory <= retained and context.after <= context.budget and context.compacted
        assert any(observation.evidence_id in b.sources for b in context.blocks)
        message_ids = {
            h.id for h in (await m.search(Query(source="message", mode="timeline", limit=50))).hits
        }
        evicted = next(
            e.ref for e in context.evicted if e.ref in message_ids and e.ref not in retained
        )
        assert (await m.page((evicted,)))[0].body and (
            await m.evidence.get(observation.evidence_id)
        ).digest
        assert (await m.context(Window(query="test", capacity=5200))).overflow
        report["D"] = dict(
            before=context.before,
            after=context.after,
            budget=context.budget,
            evictions=len(context.evicted),
            retained=len(mandatory & retained),
            required=len(mandatory),
            evidence=1,
            remaining=round(context.after / context.before, 4),
            compact_ms=round(context.compaction_ms, 3),
            assembly_ms=round(elapsed, 3),
            paged_back=True,
            overflow_detected=True,
        )
        degraded = await MemoryManager(store, Offline()).search(Query(query="OUTBOUND"))
        assert degraded.quality == "degraded" and degraded.hits
        report["ablation"] = await compare(m, semantic)
        return report
    finally:
        await engine.dispose()


def run(semantic=True):
    if not __debug__:
        raise RuntimeError("requires enabled assertions")
    with disposable() as url:
        migrate(url, "upgrade", "head")
        return asyncio.run(demonstrate(url, semantic))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    print(json.dumps(run(not parser.parse_args().offline), indent=2))
