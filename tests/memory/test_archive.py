from datetime import UTC, datetime

import pytest

from resolveos.core.errors import Failure
from resolveos.memory.archive import Archive, Submission, crm, normalize, split
from resolveos.memory.sources import Query, timeline


def at(year):
    return datetime(year, 1, 1, tzinfo=UTC)


def test_normalize():
    d = Submission(
        key="abc",
        title="abc",
        category="policy",
        starts=at(2020),
        body='{"b":1,"a":2}',
        format="json",
    )
    assert normalize(d).index("a") < normalize(d).index("b")
    with pytest.raises(Failure):
        normalize(d.model_copy(update={"body": "{"}))


def test_sections():
    body = "# Rules\n" + "word ₹ " * 200 + "\n## End\nOK"
    parts = split(body)
    assert len(parts) > 2 and parts[-1].heading == "End" and parts[0].stop > parts[1].start
    assert all(body[p.start : p.stop] == p.body and p.tokens <= 254 for p in parts)


@pytest.mark.parametrize(
    "path",
    ["../.env", "evaluation_fixtures", "reference_patches/x", "C:/secret", "operations.md/.."],
)
def test_restricted(path):
    with pytest.raises(Failure):
        crm(path)


@pytest.mark.integration
async def test_approval(stores):
    a = Archive(stores())
    d = Submission(
        key="hours",
        title="Hours",
        category="policy",
        starts=at(2023),
        body="eight",
        approval="approved",
    )
    first = await a.publish(d)
    assert (await a.publish(d)).duplicate
    with pytest.raises(Failure):
        await a.publish(d.model_copy(update={"body": "nine"}))
    second = await a.publish(
        d.model_copy(update={"body": "nine", "starts": at(2024), "replaces": first.id})
    )
    draft = await a.publish(
        Submission(key="hours", title="Hours", category="policy", starts=at(2025), body="ten")
    )
    assert (second.version, draft.version) == (2, 3)
    async with stores().transaction("test") as u:
        for year, word in [(2023, "eight"), (2025, "nine")]:
            rows = await timeline(u, Query(mode="recent", tier="archive", as_of=at(year)))
            assert [h.body for h in rows] == [word]
    assert (await a.original(first.id)).body == "eight"


@pytest.mark.integration
async def test_crm(stores):
    a = Archive(stores())
    assert (await a.load_crm("operations.md")).approval == "approved"
    assert (await a.load_crm("requests.md")).approval == "draft"
