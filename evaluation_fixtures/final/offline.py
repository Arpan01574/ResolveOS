"""Opt-in end-to-end local receipts. No live scoring or external case input."""

import json
import os
import sys
from collections import Counter
from pathlib import Path
from uuid import uuid4

import pytest

PREFIX = "tests/ui/offline_journeys.py::test_"
FIRST = PREFIX + "engineering[False]"
REPAIR = PREFIX + "engineering[True]"
PRODUCT = PREFIX + "product"
CONFLICT = PREFIX + "policy_and_conflict"
RESUME = "tests/ui/test_intake_journey.py::test_capacity_wait_restarts_same_action"
NODES = {
    FIRST: {
        "INTEGRATION": 3,
        "PROOFS": 1,
        "DELIVERY": 1,
        "MEASUREMENT": 1,
        "LESSON": 1,
        "REUSE": 1,
        "REOPENED": 1,
    },
    REPAIR: {
        "INTEGRATION": 3,
        "PROOFS": 1,
        "DRAFT": 1,
        "DELIVERY": 1,
        "MEASUREMENT": 1,
        "LESSON": 1,
        "REUSE": 1,
        "REOPENED": 1,
    },
    PRODUCT: {"INTEGRATION": 4, "PRODUCT": 1, "PRD": 1},
    CONFLICT: {"POLICY": 2, "CONFLICT": 1},
    RESUME + "[False]": {"RESTART": 1},
    RESUME + "[True]": {"RESTART": 1},
}
JOURNEYS = {
    "A": [FIRST],
    "B": [REPAIR],
    "C": [PRODUCT],
    "D": [CONFLICT],
    "E": [FIRST],
    "F": [FIRST, PRODUCT],
    "G": [RESUME + "[False]", RESUME + "[True]"],
}
SCENARIOS = {"S1": "A", "S2": "C", "S3": "D", "S4": "D", "S5": "B"}


class Receipts:
    def __init__(self):
        self.results = {name: dict(phases=[], evidence=[]) for name in NODES}

    def pytest_runtest_logreport(self, report):
        item = self.results.get(report.nodeid)
        if item is None:
            return
        item["phases"].append([report.when, report.outcome])
        if report.when == "call":
            item["evidence"] = [
                s for s in report.capstdout.splitlines() if s.startswith("CONTROLLED_")
            ]

    def valid(self, node):
        row = self.results[node]
        counts = Counter(entry.split()[0].removeprefix("CONTROLLED_") for entry in row["evidence"])
        return (
            row["phases"] == [[p, "passed"] for p in ("setup", "call", "teardown")]
            and counts == NODES[node]
        )

    def score(self, code):
        journeys = {
            key: "PASS" if all(self.valid(n) for n in group) else "UNVERIFIED"
            for key, group in JOURNEYS.items()
        }
        return dict(
            kind="CONTROLLED_INTEGRATION",
            complete=code == 0 and all(v == "PASS" for v in journeys.values()),
            journeys=journeys,
            scenarios={case: journeys[flow] for case, flow in SCENARIOS.items()},
            nodes=self.results,
            live_evaluated=False,
            human_accepted=False,
            pytest_exit=int(code),
        )


def main():
    if (
        sys.flags.optimize
        or len(sys.argv) != 1
        or Path.cwd() != Path(__file__).resolve().parents[2]
    ):
        raise SystemExit("Run without options from the checkout with assertions enabled")
    os.environ.update(
        RESOLVEOS_LLM_PROVIDER="disabled",
        RESOLVEOS_LLM_LIVE_EVAL_ENABLED="false",
        RESOLVEOS_GITHUB_ENABLED="false",
        RESOLVEOS_GITHUB_DRY_RUN="true",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        UV_OFFLINE="1",
        PYTEST_ADDOPTS="",
    )
    from resolveos.ops.generation import REVISION, SOURCE, build

    output = Path(".local-tools/cache") / ("controlled-" + uuid4().hex)
    output.mkdir(parents=True)
    plugin = Receipts()
    code = pytest.main(
        ["-q", "--tb=short", "--show-capture=no", "--basetemp=" + str(output / "db"), *NODES],
        plugins=[plugin],
    )
    result = plugin.score(code)
    if build() != (REVISION, SOURCE):
        result.update(complete=False, blocker="generation changed")
    receipt = output / "controlled.json"
    with receipt.open("x", encoding="utf8") as f:
        json.dump(dict(revision=REVISION, source_sha256=SOURCE, **result), f, indent=2)
    print(receipt, result["journeys"])
    return 0 if result["complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
