"""Execute the integration scenario set in the normal project harness. No hosted provider."""

import json
from time import perf_counter

import pytest


class Results:
    def __init__(self):
        self.passed = {}
        self.measurements = {}
        self.scripts = 0
        self.tools = 0

    def pytest_runtest_logreport(self, report):
        if report.when == "call" and report.passed:
            self.passed[report.nodeid.split("::")[-1]] = round(report.duration, 3)
            self.measurements.update(report.user_properties)
        if report.when == "teardown":
            props = dict(report.user_properties)
            self.scripts += props.get("script_steps", 0)
            self.tools += props.get("tool_calls", 0)


def main():
    if not __debug__:
        raise RuntimeError("enable assertions")
    results = Results()
    start = perf_counter()
    code = pytest.main(
        [
            "-q",
            "--tb=short",
            "--show-capture=no",
            "tests/product/test_discovery.py",
            "tests/product/test_conflicts.py",
            "tests/product/test_governance.py",
            "tests/product/test_security.py",
        ],
        plugins=[results],
    )
    print(
        json.dumps(
            dict(
                mode="synthetic contracts",
                passed=len(results.passed),
                seconds=round(perf_counter() - start, 2),
                scenarios_seconds=results.passed,
                scripted_actions=results.scripts,
                tools=results.tools,
                productivity_workflow=results.measurements,
                provider_calls=0,
                provider_tokens=0,
                reservations=0,
                paid_usd=0,
            ),
            default=str,
        )
    )
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
