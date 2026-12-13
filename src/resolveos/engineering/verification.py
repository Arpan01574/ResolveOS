"""Evidence comes from controller-owned receipts, never the candidate process."""

import hashlib
import json
import re
from typing import Literal
from uuid import UUID

from resolveos.core.errors import Failure
from resolveos.memory.contracts import Data
from resolveos.memory.evidence import validate_result
from resolveos.sandbox.controller import Result, record
from resolveos.sandbox.docker import CAP
from resolveos.sandbox.profiles import IMAGES, REGRESSION, SUITES
from resolveos.sandbox.workspace import Workspace, bounded, digest, safe

from .candidate import checked, identity
from .models import Attempt, Details, Investigation, Verification
from .registry import DATASET, VERSION


class Job(Data):
    operation: UUID
    workspace: UUID
    candidate: str
    attempt: UUID | None
    profile: str
    timeout: int


class Assessment(Data):
    outcome: Literal[
        "REPRODUCED",
        "NOT_REPRODUCED",
        "PASSED",
        "FAILED",
        "INSUFFICIENT_VERIFICATION",
        "REJECTED",
        "CANCELLED",
        "TIMED_OUT",
        "INFRASTRUCTURE_ERROR",
        "UNKNOWN_OUTCOME",
    ]
    fail_to_pass: list[str] = []
    pass_to_pass: list[str] = []
    remaining: list[str] = []
    regressions: list[str] = []
    protected_passed: int | None = None
    protected_failed: int | None = None


def assess(result: Result, baseline: Result | None = None) -> Assessment:
    validate_result(result)
    if result.status not in ("PASSED", "FAILED"):
        return Assessment.model_validate({"outcome": result.status})
    good = {k for k, v in result.checks.items() if v}
    bad = set(result.checks) - good
    counts = dict(protected_passed=len(good), protected_failed=len(bad))
    if baseline is None:
        return Assessment.model_validate(
            dict(
                outcome="NOT_REPRODUCED"
                if not bad
                else "INSUFFICIENT_VERIFICATION"
                if bad.intersection(REGRESSION)
                else "REPRODUCED",
                remaining=sorted(bad),
                **counts,
            )
        )
    validate_result(baseline)
    if (
        assess(baseline).outcome != "REPRODUCED"
        or baseline.suite != result.suite
        or baseline.images != result.images
        or not result.images
        or baseline.baseline_digest != result.baseline_digest
        or baseline.issue_id != result.issue_id
        or baseline.patch_id
        or baseline.candidate_digest != baseline.baseline_digest
        or not result.patch_id
        or result.candidate_digest == result.baseline_digest
    ):
        return Assessment(outcome="INSUFFICIENT_VERIFICATION")
    existing = {k for k, v in baseline.checks.items() if not v}
    return Assessment.model_validate(
        dict(
            outcome="FAILED" if bad else "PASSED",
            fail_to_pass=sorted(good & existing),
            pass_to_pass=sorted(good - existing),
            remaining=sorted(existing & bad),
            regressions=sorted(bad - existing),
            **counts,
        )
    )


def receipt(i: Investigation, job: Job, attempt: Attempt | None) -> tuple[Result, Details]:
    ws = checked(i, attempt) if attempt else Workspace.load(identity(i, job.operation))
    r = record(ws.id, job.operation)
    validate_result(r)
    if (
        job.workspace != ws.id
        or job.attempt != (attempt.id if attempt else None)
        or ws.issue_id != i.issue_id
        or r.issue_id != i.issue_id
        or r.suite != i.profile
        or job.profile != i.profile
        or r.patch_id != ws.patch_id
        or r.baseline_digest != i.baseline
        or digest(ws.baseline) != i.baseline
        or r.candidate_digest != job.candidate
        or job.candidate != digest(ws.files)
        or (not attempt and (ws.status != "CREATED" or ws.files != ws.baseline))
    ):
        raise Failure(409, "execution_mismatch")
    folder = safe(ws.folder / str(r.execution_id))
    artifacts = {}
    if r.status in ("FAILED", "PASSED"):
        if (
            set(r.images) != set(IMAGES)
            or any(not re.fullmatch(r"sha256:[0-9a-f]{64}", v) for v in r.images.values())
            or r.stdout_truncated
            or r.stderr_truncated
            or sorted(r.artifacts) != ["patch.diff", "stderr.log", "stdout.log"]
        ):
            raise Failure(409, "incomplete_receipt")
        files = {p: bounded(folder / p, CAP * 2) for p in r.artifacts}
        artifacts = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
        stdout = json.loads(files["stdout.log"])
        if (
            not isinstance(stdout, dict)
            or any(type(v) is not bool for v in stdout.values())
            or stdout != r.checks
            or files["patch.diff"].decode().replace("\r\n", "\n") != ws.diff()
        ):
            raise Failure(409, "invalid_artifacts")
        # A non-200 response or invalid payload cannot establish a business mismatch.
        lines = [
            x[8:] for x in files["stderr.log"].decode().splitlines() if x.startswith("reports=")
        ]
        observed = json.loads(lines[0]) if len(lines) == 1 else None
        if (
            not isinstance(observed, dict)
            or set(observed) != set(SUITES[i.profile]) - set(REGRESSION)
            or any(
                not isinstance(v, list)
                or len(v) != 2
                or any(type(n) is not int or not 0 <= n < 2**63 for n in v)
                for v in observed.values()
            )
        ):
            raise Failure(409, "missing_protected_observation")
    return r, dict(
        controller=r.model_dump(mode="json"),
        dataset=DATASET,
        version=VERSION,
        artifacts=artifacts,
        job=job.model_dump(mode="json"),
    )


def verify_stored(
    i: Investigation, v: Verification, attempt: Attempt | None, baseline: Result | None = None
) -> Result:
    try:
        job = Job.model_validate(v.report["job"])
        r, details = receipt(i, job, attempt)
        verdict = assess(r, baseline)
        if (
            v.investigation_id == i.id
            and v.id == job.operation
            and v.candidate == job.candidate
            and v.attempt_id == job.attempt
            and v.workspace == job.workspace
            and verdict.outcome == v.status
            and v.report == details | dict(assessment=verdict.model_dump())
        ):
            return r
    except (OSError, ValueError, KeyError, Failure):
        pass
    raise Failure(409, "stale_verification")
