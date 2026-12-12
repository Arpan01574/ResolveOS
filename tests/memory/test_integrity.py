from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from resolveos.core.errors import Failure
from resolveos.memory.archive import Submission
from resolveos.memory.contracts import Proposal, Source, Triple, digest
from resolveos.memory.manager import Lesson, MemoryManager
from resolveos.memory.sources import Query
from resolveos.sandbox.controller import Result

pytestmark = pytest.mark.integration


async def test_artifact_integrity(stores, core, monkeypatch, tmp_path):
    m = MemoryManager(stores())
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path))
    wid, eid = uuid4(), uuid4()
    folder = tmp_path / str(wid) / str(eid)
    folder.mkdir(parents=True)
    result = Result(
        workspace_id=wid,
        execution_id=eid,
        issue_id=stores().issue_id,
        baseline_digest="b" * 64,
        candidate_digest="a" * 64,
        patch_id=None,
        suite="isolation",
        status="FAILED",
        checks={"isolation": False},
        tests_failed=1,
        container_exit_code=1,
        started_at=datetime(2025, 1, 1, tzinfo=UTC),
        finished_at=datetime.now(UTC),
        cleanup="clean",
    )
    body = result.model_dump_json()
    artifact = folder / "result.json"
    artifact.write_text(body)
    with pytest.raises(Failure, match="digest_mismatch"):
        await m.evidence.execution(wid, eid, "0" * 64)
    with pytest.raises(Failure):
        await m.evidence.execution(Path("../"), eid, digest(body))
    ev = await m.evidence.execution(wid, eid, digest(body))
    proposal = await m.propose_lesson(
        Lesson(evidence_id=ev.id, category="execution", takeaway="Check isolation first")
    )
    lesson = await m.promote(proposal.id)
    link = await m.evidence.link(Source.DOCUMENT, lesson.id)
    assert (await m.archive.original(lesson.id)).body == proposal.body
    requester = MemoryManager(stores("owner"))
    assert not (await requester.search(Query(query="Check isolation first", mode="exact"))).hits
    with pytest.raises(Failure, match="not_found"):
        await requester.archive.original(lesson.id)
    with pytest.raises(Failure, match="not_found"):
        await requester.evidence.get(link.id)
    failed = await core.propose(
        Proposal(kind="failed_attempt", body="Synthetic probe failed", evidence_id=ev.id)
    )
    assert (await m.search(Query(mode="recent", category="failed_attempt"))).hits[0].id == failed.id
    assert (
        ev.outcome == "FAILED"
        and (await m.search(Query(mode="exact", query=str(eid)))).hits[0].state == "FAILED"
    )
    artifact.write_text("invalid")
    with pytest.raises(Failure):
        await m.evidence.execution(wid, eid, digest(body))


async def test_revocation(stores, core):
    m = MemoryManager(stores())
    data = Submission(
        key="alerts",
        body="alerts allowed",
        category="policy",
        title="alerts",
        approval="approved",
        starts=datetime(2023, 1, 1, tzinfo=UTC),
    )
    d = await m.archive.publish(data)
    e = await m.evidence.link(Source.DOCUMENT, d.id)
    assert e.digest == d.digest
    await m.archive.publish(
        Submission(
            key="alerts",
            body="alerts revoked",
            category="policy",
            title="alerts",
            approval="revoked",
            replaces=d.id,
            starts=datetime(2024, 1, 1, tzinfo=UTC),
        )
    )
    assert not (await m.search(Query(query="alerts", mode="lexical", policy=True))).hits
    previous = await m.search(Query(query="alerts", mode="lexical", tier="archive", history=True))
    assert previous.quality == "stale" and all(h.active is False for h in previous.hits)


async def test_agreement_and_conflict(stores, core):
    m = MemoryManager(stores())
    for value in ["local", "local"]:
        await core.propose(
            Proposal(
                kind="claim",
                body=value,
                triple=Triple(subject="office", attribute="scope", value=value),
            )
        )
    assert not (await core.read()).conflicts
    await core.propose(
        Proposal(
            kind="claim",
            body="remote",
            triple=Triple(subject="office", attribute="scope", value="remote"),
        )
    )
    assert (await m.search(Query(query="remote", mode="exact"))).quality == "conflicting"


async def test_no_evidence(stores, core):
    m = MemoryManager(stores())
    result = await m.search(Query(query="unrelated topic", tier="archive"))
    assert result.corrected and result.quality == "insufficient" and not result.hits


async def test_tenant_private_source(stores, core):
    r = (await core.read()).records[0]
    for user in ("outside", "peer"):
        m = MemoryManager(stores(user))
        with pytest.raises(Failure):
            await m.core.propose(Proposal(kind="claim", body="other", evidence_id=r.evidence_id))
        with pytest.raises(Failure):
            await m.archive.original(uuid4())
