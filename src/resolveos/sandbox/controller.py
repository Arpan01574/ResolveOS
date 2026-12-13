"""Persist controller decisions separately from captured process output."""

import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from .docker import Docker, Infrastructure
from .outcome import Reading, ReportScope
from .profiles import SUITES, execute, parse, pin
from .workspace import EXPORT, Workspace, atomic, bounded, capacity, root, safe


class Result(BaseModel):
    execution_id: UUID = Field(default_factory=uuid4)
    workspace_id: UUID
    issue_id: UUID | None
    baseline_digest: str
    candidate_digest: str
    patch_id: str | None
    suite: str
    status: Literal[
        "RUNNING", "PASSED", "FAILED", "TIMED_OUT", "INFRASTRUCTURE_ERROR", "REJECTED"
    ] = "RUNNING"
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    duration_ms: int = 0
    container_exit_code: int | None = None
    business: Reading | None = Field(default=None, exclude_if=lambda v: v is None)
    checks: dict[str, bool] = Field(default_factory=dict)
    tests_passed: int = 0
    tests_failed: int = 0
    tests_skipped: int = 0
    stdout_truncated: bool = False
    stderr_truncated: bool = False
    error: str | None = None
    cleanup: Literal["pending", "clean", "failed", "unneeded"] = "pending"
    artifacts: list[str] = Field(default_factory=list)
    images: dict[str, str] = Field(default_factory=dict)

    def persist(self, folder: Path) -> None:
        data = self.model_dump_json()
        atomic(folder / "result.json", data)
        print(data, file=sys.stderr)


@contextmanager
def exclusive() -> Iterator[None]:
    # Process-owned file locks release automatically after crashes.
    with safe(root() / ".controller.lock").open("a+b") as f:
        f.seek(0)
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def record(wid: UUID, eid: UUID) -> Result:
    folder = safe(safe(root() / str(UUID(str(wid)))) / str(UUID(str(eid))))
    result = Result.model_validate_json(bounded(folder / "result.json", 65536))
    if result.workspace_id != wid or result.execution_id != eid:
        raise ValueError("Mismatched result")
    return result


def remove_source(folder: Path) -> None:
    source = safe(folder / "source")
    if not source.exists():
        return
    for name in EXPORT:
        file = source / name
        safe(file.parent)
        safe(file).unlink(missing_ok=True)
    for directory in ("tests", "business_docs", "collection_crm", ""):
        path = safe(source / directory)
        if path.exists():
            path.rmdir()


def recover(wid: UUID, *, prune: bool = False) -> int:
    folder = safe(root() / str(UUID(str(wid))))
    resolved = []
    for child in folder.iterdir():
        if not child.is_dir():
            continue
        eid = UUID(child.name)
        if str(eid) != child.name or safe(child) != folder / str(eid):
            raise ValueError("Unexpected execution directory")
        result = record(wid, eid)
        if result.cleanup in ("pending", "failed"):
            if not Docker(eid, 25).cleanup():
                raise Infrastructure("cleanup_unconfirmed")
            if result.status == "RUNNING":
                result.status = "INFRASTRUCTURE_ERROR"
                result.error = "abandoned_execution"
                result.finished_at = datetime.now(UTC)
            result.cleanup = "clean"
            remove_source(child)
            result.persist(child)
        resolved.append((result.started_at, child))
    if not prune:
        return len(resolved)
    if Workspace.load(wid).issue_id or any(
        record(wid, UUID(path.name)).issue_id for _, path in resolved
    ):
        raise ValueError("Issue evidence is protected")
    for _, directory in resolved:
        for name in ("stdout.log", "stderr.log", "patch.diff", "result.json"):
            safe(directory / name).unlink(missing_ok=True)
        directory.rmdir()
    return len(resolved)


def run(
    wid: UUID,
    suite: str,
    timeout: int = 90,
    *,
    operation: UUID | None = None,
    expected: str | None = None,
    delivery: ReportScope | None = None,
) -> Result:
    with exclusive():
        ws = Workspace.load(wid)
        if expected and ws.metadata()["candidate_digest"] != expected:
            raise ValueError("Source changed")
        if operation and (ws.folder / str(operation)).exists():
            raise ValueError("Execution already reserved")
        if recover(wid) >= 10:
            raise ValueError("Execution retention limit")
        capacity()
        info = ws.metadata()
        result = Result(
            execution_id=operation or uuid4(),
            workspace_id=ws.id,
            issue_id=ws.issue_id,
            baseline_digest=info["baseline_digest"],
            candidate_digest=info["candidate_digest"],
            patch_id=ws.patch_id,
            suite=suite if suite in SUITES else "unknown",
        )
        folder = ws.folder / str(result.execution_id)
        folder.mkdir(mode=0o700)
        result.persist(folder)
        started = time.monotonic()
        docker = Docker(result.execution_id, timeout)
        try:
            if suite not in SUITES or not 1 <= timeout <= 180:
                result.status = "REJECTED"
                result.error = "invalid_profile"
                return result
            atomic(folder / "patch.diff", ws.diff())
            result.artifacts.append("patch.diff")
            docker.start()
            if operation:
                result.images = pin(docker)
            source = folder / "source"
            source.mkdir()
            for name in EXPORT:
                path = source / name
                path.parent.mkdir(exist_ok=True)
                with path.open("x", encoding="utf-8", newline="\n") as f:
                    f.write(ws.files[name])
                path.chmod(0o644)
            readings: list[Reading] = []
            if delivery and (not operation or not expected):
                raise Infrastructure("unbound_delivery")
            output = (
                execute(docker, source, suite, result.images, delivery=delivery, readings=readings)
                if delivery
                else execute(docker, source, suite, result.images)
                if operation
                else execute(docker, source, suite)
            )
            result.container_exit_code = output.code
            result.stdout_truncated = output.stdout_truncated
            result.stderr_truncated = output.stderr_truncated
            for filename, data in (("stdout.log", output.stdout), ("stderr.log", output.stderr)):
                atomic(folder / filename, data)
                result.artifacts.append(filename)
            result.checks = parse(output, suite)
            result.tests_passed = sum(result.checks.values())
            result.tests_failed = len(result.checks) - result.tests_passed
            result.status = "FAILED" if result.tests_failed else "PASSED"
            if delivery:
                if len(readings) != 1:
                    raise Infrastructure("missing_business_observation")
                result.business = readings[0]
                result.persist(folder)
        except TimeoutError:
            if suite == "timeout_probe" and not docker.probe_running:
                result.status = "INFRASTRUCTURE_ERROR"
                result.error = "probe_startup_timeout"
            else:
                result.status = "TIMED_OUT"
                result.error = "deadline"
        except (Infrastructure, OSError, subprocess.SubprocessError) as exc:
            result.status = "INFRASTRUCTURE_ERROR"
            result.error = str(exc) if isinstance(exc, Infrastructure) else type(exc).__name__
        finally:
            result.cleanup = (
                ("clean" if docker.cleanup() else "failed") if docker.started else "unneeded"
            )
            if result.cleanup != "failed":
                try:
                    remove_source(folder)
                except (OSError, ValueError):
                    result.cleanup = "failed"
            if result.cleanup == "failed" and result.status != "TIMED_OUT":
                result.status = "INFRASTRUCTURE_ERROR"
                result.error = "cleanup_unconfirmed"
            result.finished_at = datetime.now(UTC)
            result.duration_ms = int((time.monotonic() - started) * 1000)
            result.persist(folder)
        return result
