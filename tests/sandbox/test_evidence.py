"""Check evaluator evidence handling independently of Docker availability."""

import pytest

from evaluation_fixtures.crm.evaluate import require_evidence


@pytest.mark.parametrize(
    "log",
    [
        "",
        "reports={}",
        'reports={"pending":[30000,1]}',
        'reports={"pending":[12345,2]}',
        'reports={"pending":[30000,2]}\nreports={}',
    ],
)
def test_named_failure_requires_correlated_amount_and_count(log):
    with pytest.raises(RuntimeError):
        require_evidence(["pending"], log)
