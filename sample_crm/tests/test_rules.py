from datetime import datetime, time

import pytest
from pydantic import ValidationError

from sample_crm.collection_crm.analytics import Window
from sample_crm.collection_crm.config import Runtime
from sample_crm.collection_crm.dialer import evaluate
from sample_crm.collection_crm.seed import Counts, generate, scenario


@pytest.mark.parametrize(
    "clock,allowed",
    [
        ("08:59", False),
        ("09:00", True),
        ("12:00", True),
        ("18:59:59.999999", True),
        ("19:00", False),
        ("20:30", False),
    ],
)
def test_hours(clock, allowed):
    policy = dict(id="OUTBOUND", version=1, opens=time(9), closes=time(19), timezone="Asia/Kolkata")
    assert (
        evaluate(policy, datetime.fromisoformat(f"2026-01-10T{clock}+05:30"))["allowed"] is allowed
    )


def test_period():
    assert Window().parameters()["start"].isoformat() == "2025-12-31T18:30:00+00:00"
    with pytest.raises(ValidationError):
        Window.model_validate(dict(start="2026-02-01", end="2026-01-01"))


def test_synthetic():
    counts = Counts(agents=3, customers=10, payments=20, calls=5, activities=10)
    assert generate(counts) == generate(counts)
    assert generate(counts) != generate(counts.model_copy(update={"seed": 43}))
    assert all(type(row["amount_minor"]) is int and row["amount_minor"] > 0 for row in scenario())
    assert sum(row["amount_minor"] for row in scenario()[:2]) == 12000000


@pytest.mark.parametrize(
    "fields", [dict(api_key="x"), dict(database="resolveos"), dict(host="unknown")]
)
def test_config(fields):
    with pytest.raises(ValidationError):
        Runtime.model_validate(dict(api_key="k" * 40, api_password="p" * 40) | fields)
