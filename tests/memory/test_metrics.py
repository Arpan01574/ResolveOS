import pytest

from evaluation_fixtures.memory.metrics import CASES, metrics
from evaluation_fixtures.memory.runner import run


def test_denominators():
    measured = metrics(["x", "a", "a"], {"a", "b", "c", "d"})
    assert measured["rr"] == 0.5 and measured["recall"] == 0.25 and measured["precision"] == 1 / 3
    assert metrics([], set()) is None
    assert metrics(["a", "b"], {"a", "b"})["ndcg"] == 1
    assert metrics([], {"a"})["rr"] == 0


@pytest.mark.integration
def test_offline_report():
    report = run(False)
    assert report["questions"] == len(CASES) == 20
    assert report["G"]["disclosures"] == 0
    assert "semantic" not in report["ablation"]
    assert report["D"]["required"] == report["D"]["retained"]
    assert report["ablation"]["lexical"]["recall"] > 0
