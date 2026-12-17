"""Validate sandbox outcome data without a PostgreSQL-backed flow."""

from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError

from resolveos.sandbox.outcome import Reading, ReportScope


def test_report_scope_and_trusted_measurement():
    scope = ReportScope(start=date(2026, 3, 1), end=date(2026, 3, 2))
    row = dict(scope=scope, request_id=uuid4(), amount_minor=9000, count=3)
    assert Reading.model_validate_json(Reading(**row).model_dump_json(), strict=True).count == 3
    for bad in (
        {"count": True},
        {"count": -1},
        {"amount_minor": "100"},
        {"request_id": "invalid"},
        {"user": "unexpected"},
    ):
        with pytest.raises(ValidationError):
            Reading.model_validate(row | bad)
    with pytest.raises(ValidationError):
        ReportScope(start=scope.end, end=scope.start)
    with pytest.raises(ValidationError):
        ReportScope.model_validate(scope.model_dump() | {"path": "untrusted"})
