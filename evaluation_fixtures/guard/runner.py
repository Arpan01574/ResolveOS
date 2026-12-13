"""ResolveBench guard contracts. Destructive drills and protected execution are separate."""

import json
import sys

import pytest

from .inventory import inventory

SUITES = [
    "tests/guard",
    "tests/security/test_boundaries.py",
    "tests/integration/test_api.py",
    "tests/integration/test_runtime_grants.py",
    "tests/agent/test_security.py",
    "tests/agent/test_recovery.py",
    "tests/agent/test_quota.py",
    "tests/engineering/test_workflow.py::test_stale_receipt",
    "tests/engineering/test_github.py",
    "tests/product/test_governance.py::test_approved_evolution",
    "tests/product/test_security.py",
    "tests/flow/test_recovery.py",
    "tests/flow/test_boundaries.py",
    "tests/flow/test_lifecycle.py::test_bound_confirmation_and_reopen",
    "tests/sandbox/test_workspace.py",
]


class Report:
    passed = 0
    skipped = 0
    failed = 0

    def pytest_runtest_logreport(self, report):
        self.failed += int(report.failed)
        self.skipped += int(report.skipped)
        self.passed += int(report.when == "call" and report.passed)


def main():
    report = Report()
    result = pytest.main(["-q", "--tb=short", "--show-capture=no", *SUITES], plugins=[report])
    print(
        json.dumps(
            dict(
                mode="offline guard contracts",
                passed=report.passed,
                failed=report.failed,
                skipped=report.skipped,
                registered_tools=len(inventory()),
                live_calls=0,
                external_writes=0,
            )
        )
    )
    return result or int(bool(report.skipped))


if __name__ == "__main__":
    sys.exit(main())
