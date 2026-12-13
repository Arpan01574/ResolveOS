"""ResolveBench engineering. Run scripted contracts or the real protected controller."""

import argparse
import asyncio
import json
import os
from unittest.mock import patch

import pytest


async def protected(url):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from evaluation_fixtures.agent.fixture import runtime
    from evaluation_fixtures.memory.runner import setup
    from resolveos.agent.contracts import Limits
    from resolveos.engineering.views import inspect_run
    from resolveos.sandbox.workspace import digest, snapshot
    from tests.engineering.test_workflow import BOUNDARY, DASH, alternative, scenario

    before = snapshot()
    engine = create_async_engine(url, hide_parameters=True)
    results = []
    try:
        for case, spec, items in [
            ("dashboard", DASH, scenario()),
            ("date", BOUNDARY, scenario(BOUNDARY)),
            ("recovery", DASH, alternative()),
        ]:
            store, _ = await setup(async_sessionmaker(engine, expire_on_commit=False))
            with patch.dict(
                os.environ,
                RESOLVEOS_ENGINEERING_ORG=str(store.organization_id),
                RESOLVEOS_ENGINEERING_BASELINE=digest(before),
                RESOLVEOS_GITHUB_ENABLED="false",
            ):
                rt = runtime(store, url, *items)
                rid = await rt.start(
                    engineering=spec, limits=Limits(calls=14, tools=12, seconds=360)
                )
                await rt.resume(rid)
                details = await inspect_run(store, rid)
                verdicts = [x["assessment"] for x in details["receipts"]]
                outcomes = [x["outcome"] for x in verdicts]
                expected = ["REPRODUCED"] + (["FAILED"] if case == "recovery" else []) + ["PASSED"]
                passed = (
                    outcomes == expected
                    and details["status"] == "WAITING_FOR_REVIEW"
                    and details["attempts"][-1]["verified"]
                )
                if case == "recovery" and passed:
                    passed = (
                        verdicts[1]["remaining"] == ["pending", "refunded"]
                        and details["spend"]["reflections"] == 1
                    )
                results.append(
                    dict(
                        case=case,
                        run_id=str(rid),
                        baseline=details["baseline"],
                        attempts=details["attempts"],
                        profile=spec.profile,
                        disposition=details["status"],
                        review="controlled" if details["publication"] else None,
                        receipts=[
                            dict(
                                id=r["id"],
                                execution=r.get("controller", {}).get("execution_id"),
                                ms=r.get("controller", {}).get("duration_ms"),
                                cleanup=r.get("controller", {}).get("cleanup"),
                            )
                            for r in details["receipts"]
                        ],
                        observations=[f["tool"] or "reflection" for f in details["findings"]],
                        outcomes=outcomes,
                        passed=passed,
                        spend=details["spend"],
                        checks=verdicts,
                    )
                )
                if before != snapshot():
                    raise RuntimeError("baseline changed")
    finally:
        await engine.dispose()
    blocked = sum("INFRASTRUCTURE_ERROR" in x["outcomes"] for x in results)
    print(
        json.dumps(
            dict(
                mode="docker_reference_only",
                assigned=len(results),
                infrastructure_blocked=blocked,
                results=results,
            )
        )
    )
    return int(not all(x["passed"] for x in results))


class Cases:
    def __init__(self):
        self.passed = []

    def pytest_runtest_logreport(self, report):
        if report.when == "call" and report.passed:
            self.passed.append(report.nodeid)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--docker",
        action="store_true",
        help="Run the isolated graph on reference edits without controller substitution",
    )
    parser.add_argument(
        "--policy",
        action="store_true",
        help="Also run the existing 24 scenarios including both policy directions",
    )
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("enable assertions")
    if args.docker:
        from tests.disposable import disposable, migrate

        with disposable() as url:
            migrate(url, "upgrade", "head")
            return asyncio.run(protected(url))
    if args.policy:
        from evaluation_fixtures.agent.runner import metrics, run

        rows = run()
        print(json.dumps(dict(agent_cases=len(rows), metrics=metrics(rows))))
    cases = Cases()
    code = pytest.main(
        ["-q", "--tb=short", "--show-capture=no", "tests/engineering"], plugins=[cases]
    )
    print(
        json.dumps(
            dict(
                mode="contracts",
                passed=len(cases.passed),
                live_executed=0,
                protected_executed=0,
                verified_repairs=0,
            )
        )
    )
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
