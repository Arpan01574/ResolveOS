import asyncio
from uuid import UUID

import pytest
from pydantic import ValidationError

from resolveos.core.errors import Failure
from resolveos.memory.contracts import Kind, Proposal, State, Triple
from resolveos.memory.core import WorkingMemory

pytestmark = pytest.mark.integration


async def test_init(stores):
    w = WorkingMemory(stores())
    a, b = await asyncio.gather(w.initialize(), w.initialize())
    assert a == b and a.version == 1 and a.records[0].kind == Kind.CLAIM
    assert a.records[0].evidence_id and a.records[0].state == State.UNVERIFIED


async def test_answer(core, ctx, issue, stores):
    q = await core.propose(Proposal(kind="question", body="Which month?"))
    res = await ctx.client.post(
        issue + "/messages", headers=ctx.auth(), json={"content": "November"}
    )
    a = await core.answer(q.id, UUID(res.json()["id"]))
    assert a.answer_id and (await WorkingMemory(stores("owner")).read()).records[-1] == a
    assert [r.version for r in await core.history()] == [3, 2, 1]


async def test_parallel_stale(core):
    changes = await asyncio.gather(
        *(core.propose(Proposal(kind="fact", body=v, expected=1)) for v in ["one", "two"]),
        return_exceptions=True,
    )
    assert [c.code for c in changes if isinstance(c, Failure)] == ["stale_memory"]
    assert (await core.read()).version == 2
    await asyncio.gather(*(core.propose(Proposal(kind="claim", body=v)) for v in ["three", "four"]))
    assert len((await core.read()).records) == 4


async def test_hypothesis(core):
    h = await core.propose(Proposal(kind="hypothesis", body="Payment failed"))
    assert (await core.reject(h.id, "no support")).state == State.REJECTED
    with pytest.raises(Failure):
        await core.reject(h.id, "again")
    with pytest.raises(ValidationError):
        Proposal(kind="observation", body="verified")
    with pytest.raises(ValidationError):
        Proposal(kind="fact", body="claim", state="verified")


async def test_pin_and_supersede(core, stores):
    a, b = (
        (await core.read()).records[0],
        await core.propose(Proposal(kind="claim", body="revised")),
    )
    assert (await core.pin(a.id, "important")).pin
    with pytest.raises(Failure):
        await WorkingMemory(stores("owner")).pin(a.id, "discard", remove=True)
    with pytest.raises(Failure):
        await core.supersede(a.id, b.id, "revised")
    await core.pin(a.id, "reviewed", remove=True)
    assert (await core.supersede(a.id, b.id, "revised")).replacement_id == b.id
    assert (await core.read()).records == [b]


async def test_structured_conflict(core, stores):
    async def claim(actor, value):
        return await WorkingMemory(stores(actor)).propose(
            Proposal(
                kind="requirement",
                body="Allow " + value,
                triple=Triple(subject="reports", attribute="scope", value=value),
            )
        )

    a, b = await claim("stake", "all"), await claim("owner", "assigned")
    assert a.actor_id != b.actor_id
    c = (await core.read()).conflicts[0]
    assert c == await core.conflict(b.id, a.id, "repeat")
    evidence = (await core.read()).records[0].evidence_id
    with pytest.raises(Failure):
        await WorkingMemory(stores("stake")).resolve(c.id, a.id, evidence, "review")
    resolved = await core.resolve(c.id, a.id, evidence, "review")
    assert resolved.resolved_by and not (await core.read()).conflicts
    assert (await core.read()).records[-2].state == State.DISPUTED


async def test_rollback(core):
    before = await core.read()
    with pytest.raises(Failure):
        async with core.store.transaction("test", write=True) as u:
            await u.log("rollback")
            raise Failure(409, "rollback")
    assert await core.read() == before
