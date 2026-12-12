from datetime import UTC, datetime
from uuid import uuid4

import pytest

from resolveos.core.errors import Failure
from resolveos.memory.contracts import Capture, Source
from resolveos.memory.evidence import EvidenceService, validate_result
from resolveos.memory.manager import MemoryManager
from resolveos.memory.sources import Query, timeline
from resolveos.sandbox.controller import Result

pytestmark = pytest.mark.integration


async def test_history(core, stores):
    async with stores().transaction("history") as u:
        rows = await timeline(u, Query(mode="timeline"))
        assert {r.source for r in rows} == {"message", "event", "revision", "record", "evidence"}
        assert rows[0].source == "message"
        assert not await timeline(u, Query(mode="recent", before=rows[0].occurred))
        assert len(await timeline(u, Query(mode="recent", after=rows[0].occurred, limit=2))) == 2
        event = next(r for r in rows if r.source == "event")
        assert (await timeline(u, Query(mode="exact", query=event.reference)))[0].id == event.id
    proof = await EvidenceService(stores()).link(Source.EVENT, event.id)
    async with stores("owner").transaction("read") as u:
        assert not await timeline(u, Query(mode="exact", query=event.reference))
    with pytest.raises(Failure):
        await EvidenceService(stores("owner")).get(proof.id)


async def test_captured(core, stores):
    service = EvidenceService(stores())
    item = await service.observe(
        Capture(
            source="diagnostic", reference="audit.run", scope="January settled", excerpt="Total 42"
        )
    )
    assert item.state == "verified"
    ev = await service.get(item.evidence_id)
    assert ev.body == "Total 42" and len(ev.digest) == 64
    with pytest.raises(Failure):
        await service.link(Source.MESSAGE, uuid4())


@pytest.mark.parametrize("role", ["owner", "stake"])
async def test_technical_records_stay_private(core, stores, role):
    from resolveos.memory.context import Window
    from resolveos.memory.contracts import Proposal

    staff = MemoryManager(stores("engineer"))
    viewer = MemoryManager(stores(role))
    item = await staff.evidence.observe(
        Capture(source="diagnostic", reference="sample", scope="test", excerpt="technicalmarker")
    )
    hypothesis = await core.propose(Proposal(kind="hypothesis", body="technicalmarker"))
    await core.reject(hypothesis.id, "technicalmarker")
    query = Query(query="technicalmarker", mode="lexical")
    assert (await staff.search(query)).hits
    assert not (await viewer.search(query)).hits
    for ref in (item.id, hypothesis.id, item.evidence_id):
        with pytest.raises(Failure):
            await viewer.page((ref,))
    with pytest.raises(Failure):
        await viewer.evidence.get(item.evidence_id)
    assert "technicalmarker" not in (await viewer.core.read()).model_dump_json()
    assert "technicalmarker" not in str(await viewer.core.history())
    assert "technicalmarker" not in (await viewer.context(Window(query="topic"))).model_dump_json()
    assert any(r.kind == "claim" for r in (await viewer.core.read()).records)


def synthetic(**kw):
    return Result(
        patch_id=None,
        workspace_id=uuid4(),
        issue_id=None,
        baseline_digest="a" * 64,
        candidate_digest="b" * 64,
        suite="isolation",
        started_at=datetime(2025, 1, 1, tzinfo=UTC),
        finished_at=datetime.now(UTC),
        cleanup="clean",
        **kw,
    )


def test_failed_contract():
    r = synthetic(
        status="FAILED", container_exit_code=1, tests_failed=1, checks={"isolation": False}
    )
    assert "FAILED" in validate_result(r)
    r.tests_failed = 0
    with pytest.raises(Failure):
        validate_result(r)


def test_infrastructure():
    r = synthetic(status="INFRASTRUCTURE_ERROR", error="docker_cli_missing")
    assert "INFRASTRUCTURE_ERROR" in validate_result(r) and "failed=0" in validate_result(r)
