from types import SimpleNamespace
from uuid import uuid4

import pytest

from evaluation_fixtures.final.scoped import reconcile


def test_reject_non_live_or_mixed_receipts():
    run, action = uuid4(), uuid4()
    event = dict(
        id="event",
        model="provider",
        task="reasoning",
        status=200,
        inputs=80,
        outputs=30,
        outcome="validated",
    )
    receipt = event | dict(campaign="one", resolution=str(run), correlation=str(action))
    row = SimpleNamespace(id=action, run_id=run, usage={"invocations": [event]})
    assert reconcile([row], [receipt], "one")["reported_input"] == 80
    for invalid in (
        [],
        [receipt | {"campaign": "two"}],
        [receipt | {"resolution": str(uuid4())}],
        [receipt | {"correlation": str(uuid4())}],
        [receipt | {"outputs": 31}],
        [receipt | {"outcome": "reserved"}],
        [receipt, receipt],
    ):
        with pytest.raises(ValueError):
            reconcile([row], invalid, "one")
    with pytest.raises(ValueError):
        reconcile([], [], "one")
