"""Bind a real protected reference result, change only the disposable workspace, check authority."""

import asyncio
import os
from tempfile import mkdtemp
from unittest.mock import patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.memory.runner import setup
from resolveos.core.errors import Failure
from resolveos.engineering.publication import find
from resolveos.engineering.review import evidence
from resolveos.sandbox.workspace import Workspace, digest, snapshot
from tests.disposable import disposable, migrate
from tests.engineering.test_workflow import pending


async def evaluate(url):
    engine = create_async_engine(url, hide_parameters=True)
    original = snapshot()
    try:
        store, _ = await setup(async_sessionmaker(engine, expire_on_commit=False))
        with patch.dict(
            os.environ,
            RESOLVEOS_ENGINEERING_ORG=str(store.organization_id),
            RESOLVEOS_ENGINEERING_BASELINE=digest(original),
            RESOLVEOS_GITHUB_ENABLED="false",
            RESOLVEOS_GITHUB_DRY_RUN="true",
        ):
            rt, rid, iid, answer = await pending(store, url)
            await rt.respond(rid, iid, answer)
            async with store.transaction("approved") as u:
                run, investigation, pub = await find(u, rid)
                assert pub.status == "APPROVE" and pub.target["mode"] == "preview"
                attempt, receipt, _ = await evidence(u, run, investigation)
                assert receipt.status == "PASSED"
            ws = Workspace.load(attempt.workspace)
            initial = ws.files.copy()
            ws.files["collection_crm/analytics.py"] += "\n# Synthetic material change\n"
            ws.save()
            try:
                async with store.transaction("stale_candidate") as u:
                    run, investigation, pub = await find(u, rid)
                    assert pub.status == "APPROVE"
                    try:
                        await evidence(u, run, investigation)
                    except Failure as error:
                        assert error.code in {"stale_verification", "workspace_changed"}
                        print("prior approval retained, changed candidate rejected", error.code)
                    else:
                        raise AssertionError("Changed candidate authorized")
            finally:
                ws.files = initial
                ws.save()
            assert snapshot() == original
    finally:
        await engine.dispose()


if __name__ == "__main__":
    with disposable() as db, patch.dict(os.environ, RESOLVEOS_ARTIFACTS=mkdtemp(prefix="binding-")):
        migrate(db, "upgrade", "head")
        asyncio.run(evaluate(db))
