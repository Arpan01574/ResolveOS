"""ResolveBench ownership contracts. Only successfully asserted scenarios count."""

import json
from collections import Counter
from statistics import median
from time import perf_counter, process_time

import pytest

from evaluation_fixtures.product.runner import Results


class Observations(Results):
    def __init__(self):
        super().__init__()
        self.totals = Counter()
        self.states = Counter()
        self.attempts = Counter()
        self.delay = []
        self.duration = []

    def pytest_runtest_logreport(self, report):
        super().pytest_runtest_logreport(report)
        if report.when == "teardown" and report.nodeid.split("::")[-1] in self.passed:
            metrics = dict(report.user_properties)["flow"]
            self.delay.extend(metrics.pop("queue_ms"))
            self.duration.extend(metrics.pop("duration_ms"))
            self.states.update(metrics.pop("states"))
            self.attempts.update(metrics.pop("attempts"))
            self.totals.update(metrics)


def distribution(samples):
    if not samples:
        return {"n": 0}
    return dict(n=len(samples), median=median(samples), maximum=max(samples))


def main():
    if not __debug__:
        raise RuntimeError("enable assertions")
    obs = Observations()
    start = perf_counter()
    cpu = process_time()
    code = pytest.main(["-q", "--tb=short", "--show-capture=no", "tests/flow"], plugins=[obs])
    print(
        json.dumps(
            dict(
                mode="synthetic runtime contracts",
                passed=len(obs.passed),
                seconds=round(perf_counter() - start, 2),
                parent_cpu_seconds=round(process_time() - cpu, 3),
                totals=obs.totals,
                states=obs.states,
                attempts=obs.attempts,
                queue_ms=distribution(obs.delay),
                execution_ms=distribution(obs.duration),
                scenarios_seconds=obs.passed,
                provider_calls=0,
                provider_tokens=0,
                reservations=0,
                paid_usd=0,
            )
        )
    )
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
