"""Run only via the Docker controller. A daemon outage is never an expected test failure."""

import json
import sys
from pathlib import Path

from resolveos.sandbox.controller import run
from resolveos.sandbox.workspace import PATCH_LIMIT, Workspace, bounded, digest, snapshot

BASE = Path(__file__).parent
KNOWN_REPORTS = {
    "failed": [15000000, 3],
    "pending": [30000, 2],
    "refunded": [16000, 1],
    "midnight": [41000, 3],
}


def require_evidence(expected, log):
    """Do not accept a failed request or an unrelated mismatch as a known defect."""
    reports = [
        line.removeprefix("reports=") for line in log.splitlines() if line.startswith("reports=")
    ]
    if len(reports) != 1:
        raise RuntimeError("Missing or ambiguous protected report")
    observed = json.loads(reports[0])
    for name in expected:
        if observed.get(name) != KNOWN_REPORTS[name]:
            raise RuntimeError(f"Expected discrepancy not reproduced for {name}")


def attempt(suite, expected, patch=None, timeout=90):
    ws = Workspace.create()
    try:
        if patch:
            ws.apply(bounded(BASE / patch, PATCH_LIMIT))
        result = run(ws.id, suite, timeout)
        print(result.model_dump_json())
        if result.status == "INFRASTRUCTURE_ERROR":
            raise SystemExit("Cannot verify execution: " + str(result.error))
        if result.cleanup != "clean":
            raise RuntimeError("Managed cleanup not verified")
        if suite == "timeout_probe":
            if result.status != "TIMED_OUT":
                raise RuntimeError("Timeout verification failed")
        elif result.status != ("FAILED" if expected else "PASSED") or {
            k for k, v in result.checks.items() if not v
        } != set(expected):
            raise RuntimeError("Unexpected verification outcome")
        elif expected:
            if result.stderr_truncated:
                raise RuntimeError("Truncated protected report")
            log = ws.folder / str(result.execution_id) / "stderr.log"
            require_evidence(expected, bounded(log, 256 * 1024).decode())
    finally:
        ws.discard()


def main():
    before = snapshot()
    specs = [
        json.loads(p.read_text(encoding="utf8"))
        for p in sorted((BASE / "case_manifests").glob("*.json"))
    ]
    if len(specs) != 2 or any(spec["baseline_digest"] != digest(before) for spec in specs):
        raise SystemExit("Check the baseline and evaluator manifests before running")
    attempt("isolation", [])
    attempt("timeout_probe", [], timeout=10)
    for spec in specs:
        attempt(spec["suite"], spec["fail_to_pass_tests"])
        if spec["case_id"] == "CRM-BUG-001":
            attempt(spec["suite"], ["pending", "refunded"], "failed_patch_examples/partial.json")
        attempt(spec["suite"], [], spec["reference_patch"])
    if snapshot() != before:
        raise RuntimeError("Baseline changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
