from types import SimpleNamespace

import pytest

from evaluation_fixtures.final.contracts import grade
from evaluation_fixtures.final.runner import decode, live, select


def test_modes():
    assert set(select("protected", "S5", None)) == {"crm", "protected"}
    assert list(select("contracts", "S3", None)) == ["agent"]
    with pytest.raises(ValueError):
        select("contracts", "H1", None)
    with pytest.raises(ValueError):
        select("browser", None, None)
    with pytest.raises(ValueError):
        select("software", None, "protected")


def test_no_live_by_default():
    assert (
        live(SimpleNamespace(authorize_free_dashboard=False, scenario="S1"))["status"] == "BLOCKED"
    )
    with pytest.raises(ValueError):
        live(SimpleNamespace(authorize_free_dashboard=True, confirm_free_plan=False))


def test_empty_denominator_and_incomplete_proposals():
    assert grade([])["macro_f1"] is None
    row = dict(label="BUG", committed=False, cited=0, relevant=0)
    result = grade([dict(row, actual=None), dict(row, actual="BUG")])
    assert result["completed"] == result["correct"] == 1
    assert result["assigned"] == 2 and result["committed"] == 0
    assert result["macro_f1"] == pytest.approx(2 / 3)
    assert result["relevance"] is None


def test_missing_receipt_and_skips():
    with pytest.raises(ValueError):
        decode("crm", '{"status":"PASSED"}')
    with pytest.raises(ValueError):
        decode("tests", "missing")
    assert decode("tests", "2 passed, 1 skipped")["skipped"] == 1
    assert decode("product", '{"message":"unrelated"}\n{"passed":2}') == {"passed": 2}
