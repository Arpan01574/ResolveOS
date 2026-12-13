import os
import time
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from evaluation_fixtures.flow.fixture import enroll, report
from resolveos.flow.models import Job, Pulse
from resolveos.ops.retention import retention
from resolveos.sandbox import controller
from resolveos.sandbox.workspace import Workspace


@pytest.mark.integration
async def test_disposable_cleanup(ctx, tmp_path, monkeypatch):
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path))
    st = await report(ctx)
    await enroll(ctx, st)
    active = Workspace.create(st.issue_id)
    evidence = Workspace.create(st.issue_id)
    historical = Workspace.create(st.issue_id)
    result = controller.Result(
        workspace_id=historical.id,
        issue_id=st.issue_id,
        baseline_digest="a" * 64,
        candidate_digest="b" * 64,
        patch_id=None,
        suite="retention_fixture",
        status="PASSED",
        cleanup="clean",
    )
    directory = historical.folder / str(result.execution_id)
    directory.mkdir()
    result.persist(directory)
    other = tmp_path / "unrelated"
    other.write_text("keep")
    scratch = Workspace.create()
    scratch.discard()
    old = time.time() - 40 * 86400
    for ws in (active, evidence, historical, scratch):
        os.utime(ws.folder / "workspace.json", (old, old))
    async with ctx.db.begin() as db:
        for running in (True, False):
            db.add(
                Pulse(
                    id=uuid4(),
                    organization_id=ctx.org.id,
                    running=running,
                    active=0,
                    failures=0,
                    beat=func.now() - timedelta(days=40),
                    deadline=func.now(),
                    profile="TRACK",
                )
            )
    for apply in (False, True):
        async with ctx.db.begin() as db:
            data = await retention(db, ctx.org.id, apply=apply)
            assert (
                data["eligible_artifacts"]
                == data["eligible_pulses"]
                == data["protected_pulses"]
                == 1
            )
            assert data["protected_artifacts"] == 4 and data["bytes"] > 0
            assert scratch.folder.exists() != apply
            assert await db.scalar(
                select(Job.id).where(Job.issue_id == st.issue_id, Job.state == "PENDING")
            )
            assert await db.scalar(
                select(func.count()).select_from(Pulse).where(Pulse.organization_id == ctx.org.id)
            ) == 2 - int(apply)
        for ws in (active, evidence, historical):
            assert Workspace.load(ws.id) == ws
        assert other.read_text() == "keep"
        assert controller.record(historical.id, result.execution_id) == result
    with pytest.raises(ValueError, match="protected"):
        controller.recover(historical.id, prune=True)
    assert directory.exists()


def test_storage_admission(tmp_path, monkeypatch):
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path))
    monkeypatch.setenv("RESOLVEOS_STORAGE_MIB", "4")
    (tmp_path / "other").write_bytes(bytes(1024**2 + 1))
    with pytest.raises(ValueError, match="capacity"):
        Workspace.create()
