from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text

from resolveos.memory.archive import Archive
from resolveos.memory.embeddings import LOCAL, Unavailable, validated
from resolveos.memory.index import reindex
from resolveos.memory.retrieval import Ranking, fuse, search
from resolveos.memory.sources import Hit, Query


class Fixture:
    model = "unit@1"

    async def embed(self, texts):
        return [[1.0] + [0.0] * 383 for _ in texts]


class Missing(Fixture):
    async def embed(self, texts):
        raise Unavailable("offline")


@pytest.mark.parametrize("v", [[0.0] * 384, [1.0], [float("nan")] * 384, [float("inf")] * 384])
def test_vector_validation(v):
    with pytest.raises(Unavailable):
        validated([v], 1)


def test_rrf():
    a = Hit(
        id=uuid4(),
        issue_id=None,
        source="chunk",
        category="test",
        reference="abc",
        actor=uuid4(),
        occurred=datetime.now(UTC),
        state="draft",
        body="a",
        version=1,
        parent=None,
        heading="",
        starts=None,
        ends=None,
    )
    b = a.model_copy(update={"id": uuid4()})
    ranked = fuse({"lexical": [a, b, a], "semantic": [b]}, Ranking())
    assert len(ranked) == 2 and ranked[0].id == b.id and ranked[0].score == 1 / 61 + 1 / 62
    assert [r.id for r in fuse({"lexical": [a, b], "semantic": [b, a]}, Ranking())] == sorted(
        [a.id, b.id]
    )


@pytest.mark.integration
async def test_index_and_search(stores, core):
    s = stores()
    await Archive(s).load_crm("operations.md")
    q = Query(query="OUTBOUND", tier="archive", policy=True)
    first = await reindex(s, Missing())
    assert first.failures and first.error == "offline"
    async with s.transaction("test") as u:
        fallback = await search(u, q, Missing(), Ranking())
        assert fallback.quality == "degraded" and fallback.hits[0].lexical == 1
    index = await reindex(s, Fixture())
    assert index.indexed == first.failures and not (await reindex(s, Fixture())).indexed
    async with s.transaction("test") as u:
        res = await search(u, q, Fixture(), Ranking())
        assert res.semantic == "complete" and res.hits[0].semantic
        assert (await search(u, q, Missing(), Ranking())).error == "offline"
        await u.db.execute(
            text(
                "UPDATE memory_vectors SET digest=repeat('a',64) WHERE organization_id=:o AND source='message'"
            ),
            {"o": s.organization_id},
        )
    assert (await reindex(s, Fixture())).indexed == 1
    other = Fixture()
    other.model = "incompatible"
    async with s.transaction("test") as u:
        assert (await search(u, q, other, Ranking())).semantic == "unavailable"


@pytest.mark.parametrize("value", [[], [""], ["long" * 3000], ["a"] * 17])
async def test_input_bounds(value):
    with pytest.raises(Unavailable):
        await LOCAL.embed(value)
