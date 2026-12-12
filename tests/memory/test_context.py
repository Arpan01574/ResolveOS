from uuid import uuid4

import pytest
from pydantic import ValidationError

from resolveos.core.errors import Failure
from resolveos.memory.context import Block, Bytes, Window, compact
from resolveos.memory.contracts import Proposal
from resolveos.memory.manager import Lesson, MemoryManager
from resolveos.memory.sources import Query


def test_budget():
    w = Window(query="test")
    assert w.budget == 10900
    with pytest.raises(ValidationError):
        Window(query="test", capacity=5100)
    with pytest.raises(ValidationError):
        Window(query="test", output=-1)


def test_compact():
    a = Block(tier="input", ref=uuid4(), label="q", content="keep", mandatory=True)
    b = Block(tier="recall", ref=uuid4(), label="x", content="long" * 200)
    c = compact(
        [b, a, a.model_copy(update={"mandatory": False})],
        Window(query="current", capacity=5600),
        Bytes(),
        "unused",
        1,
    )
    assert c.blocks == [a] and c.after <= 500 and c.before > 500
    assert {e.reason for e in c.evicted} == {"budget", "duplicate"}


@pytest.mark.integration
async def test_overflow(core, stores):
    m = MemoryManager(stores())
    r = await core.propose(Proposal(kind="constraint", body="Retain"))
    await core.pin(r.id, "important")
    c = await m.context(Window(query="current", capacity=5101))
    assert c.overflow and c.after == 0 and c.mandatory > c.budget and not c.blocks
    c = await m.context(Window(query="current", exclude=(r.id,)))
    assert c.blocks[0].content == "current" and any(b.ref == r.id for b in c.blocks)
    assert sum(len((b.model_dump_json() + "\n").encode()) for b in c.blocks) == c.after


@pytest.mark.integration
async def test_paging(core, stores):
    m = MemoryManager(stores())
    msg = (await m.search(Query(mode="recent", source="message"))).hits[0]
    c = await m.context(Window(query="test", exclude=(msg.id,)))
    assert any(e.ref == msg.id for e in c.evicted)
    assert (await m.page((msg.id,)))[0].body == msg.body
    c = await m.context(Window(query="test", requested=(msg.id,)))
    assert any(b.ref == msg.id for b in c.blocks)
    assert (await core.read()).version == 1


@pytest.mark.integration
async def test_consolidation(core, stores):
    m = MemoryManager(stores())
    lesson = Lesson(
        evidence_id=(await core.read()).records[0].evidence_id, takeaway="Record reporting window"
    )
    p = await m.propose_lesson(lesson)
    assert p.state == "unverified" and p == await m.propose_lesson(lesson)
    with pytest.raises(Failure):
        await MemoryManager(stores("engineer")).promote(p.id)
    doc = await m.promote(p.id)
    assert (
        doc.candidate_id == p.id
        and doc.issue_id == m.store.issue_id
        and (await m.promote(p.id)).duplicate
    )
    assert (await m.search(Query(query="window", mode="lexical", tier="archive"))).hits[
        0
    ].parent == doc.id
