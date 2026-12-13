from uuid import uuid4

import pytest

from resolveos.core.errors import Failure
from resolveos.engineering.candidate import prepare
from resolveos.engineering.contracts import Candidate
from resolveos.engineering.index import Inspect, Locate, inspect, locate, parse, symbols
from resolveos.engineering.models import Investigation
from resolveos.sandbox.workspace import EDITABLE, digest, snapshot


def test_unfamiliar_symbol():
    before = snapshot()
    files = before.copy()
    path = EDITABLE[1]
    files[path] += """
class ReceiptQueue:
    async def overdue_balance(self):
        return calculate_balance()
def calculate_balance():
    raise RuntimeError('must never execute')
"""
    hit = locate(files, Locate(query="overdue balance"), "late receipt balance")["possible"][0]
    assert hit["symbol"].endswith("ReceiptQueue.overdue_balance")
    row = inspect(files, Inspect(symbol=path + ":calculate_balance"))
    assert row["possible_callers"] and "RuntimeError" in row["source"]
    assert parse.cache_info().hits and all("overdue_balance" not in s.name for s in symbols(before))
    assert digest(before) != row["revision"] and before == snapshot()


@pytest.mark.parametrize(
    "name,content",
    [
        ("../test.py", ""),
        ("tests/private.py", ""),
        (EDITABLE[0], "x" * 65537),
        (EDITABLE[0], "def :"),
        (EDITABLE[0], "(" * 400 + "5" + ")" * 400),
    ],
)
def test_bounded(name, content):
    with pytest.raises(ValueError):
        parse(name, content)


@pytest.mark.parametrize(
    "case",
    ["duplicate", "ambiguous", "protected", "stale", "syntax", "traversal", "secret", "no_op"],
)
def test_invalid_changes(tmp_path, monkeypatch, case):
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path))
    files = snapshot()
    i = Investigation(id=uuid4(), issue_id=uuid4(), baseline=digest(files))
    path = {"protected": "tests/test_window.py", "traversal": "../analytics.py"}.get(
        case, EDITABLE[0]
    )
    before = "def " if case == "ambiguous" else "class Window("
    after = {"syntax": "def :", "secret": "password = 'fake'", "no_op": before}.get(
        case, "# isolated\nclass Window("
    )
    p = Candidate.model_validate(
        dict(
            baseline="a" * 64 if case == "stale" else i.baseline,
            hypothesis=uuid4(),
            risk="other callers",
            rationale="change",
            patch={"edits": [dict(path=path, before=before, after=after)]},
        )
    )
    seen = set()
    if case == "duplicate":
        seen.add(digest(prepare(i, uuid4(), files, p, seen).files))
    with pytest.raises((Failure, ValueError)):
        prepare(i, uuid4(), files, p, seen)
    assert snapshot() == files
