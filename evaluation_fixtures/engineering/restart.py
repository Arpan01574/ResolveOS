"""Operator-only crash drill. Scripted proposals, real PostgreSQL, real protected Docker jobs."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.agent.fixture import runtime
from evaluation_fixtures.memory.runner import setup
from resolveos.engineering.views import inspect_run
from resolveos.memory.store import Store
from resolveos.sandbox import controller
from resolveos.sandbox.workspace import Workspace, digest, snapshot
from tests.disposable import disposable, migrate
from tests.engineering.test_workflow import DASH, scenario

STAGES = ("start", "proposal", "observation", "workspace", "patch", "receipt", "review", "check")
BASE = "e199e81db827cf144b51fbb6261a737031e5119721fc3f7976f9566a037f6fdc"


def stop() -> None:
    # Only in the dedicated child. Deliberately bypass normal transaction teardown.
    os._exit(73)


async def worker(url, stage, path):
    assert digest(snapshot()) == BASE
    engine = create_async_engine(url, hide_parameters=True)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        if stage == "start":
            store, _ = await setup(factory)
        else:
            org, actor, issue, rid = map(UUID, path.read_text().split())
            store = Store(factory, org, actor, issue)
        os.environ.update(
            RESOLVEOS_ENGINEERING_ORG=str(store.organization_id),
            RESOLVEOS_ENGINEERING_BASELINE=BASE,
            RESOLVEOS_GITHUB_ENABLED="false",
        )
        if stage == "start":
            rid = await runtime(store, url).start(engineering=DASH)
            path.write_text(f"{store.organization_id} {store.user_id} {store.issue_id} {rid}")
            stop()

        if stage == "check":
            details = await inspect_run(store, rid)
            assert details["status"] == "WAITING_FOR_REVIEW"
            assert details["publication"]["status"] == "PENDING"
            material = details["publication"]["review"]["material"]
            assert material["destination"]["mode"] == "preview"
            assert [v["outcome"] for v in details["receipts"]] == ["REPRODUCED", "PASSED"]
            assert len(details["attempts"]) == 1 and details["attempts"][0]["verified"]
            assert details["spend"]["calls"] == 6 and details["spend"]["executions"] == 2
            assert details["spend"]["attempts"] == 1
            events = await runtime(store, url).events(rid)
            assert sum(e["kind"] == "CANDIDATE_PREPARED" for e in events) == 1
            print(
                json.dumps(
                    dict(
                        run=str(rid),
                        spend=details["spend"],
                        preview=material["preview"],
                        receipts=[v["id"] for v in details["receipts"]],
                    )
                )
            )
            return

        # Resume after the last committed decision. A replay must use the journaled proposal.
        offset = dict(proposal=0, observation=1, workspace=2, patch=4, receipt=4, review=5)[stage]
        rt = runtime(store, url, *scenario()[offset:])
        decide, execute = rt.decide, rt.execute
        create, apply, run = Workspace.create, Workspace.apply, controller.run

        async def proposed(run_id, step):
            await decide(run_id, step)
            if step == 1:
                stop()

        async def executed(run_id, step):
            await execute(run_id, step)
            if step == 2:
                stop()

        def interrupt(fn):
            def after(*args, **kwargs):
                fn(*args, **kwargs)
                stop()

            return after

        if stage == "proposal":
            rt.decide = proposed
        elif stage == "observation":
            rt.execute = executed
        elif stage == "workspace":
            Workspace.create = staticmethod(interrupt(create))
        elif stage == "patch":
            Workspace.apply = interrupt(apply)
        elif stage == "receipt":
            controller.run = interrupt(run)
        state = await rt.resume(rid)
        if stage == "review" and state["status"] == "WAITING_FOR_REVIEW":
            stop()
        raise RuntimeError(f"Missed interruption {stage} ({state['status']})")
    finally:
        await engine.dispose()


def main():
    if sys.argv[1:] != ["--docker"]:
        raise SystemExit("Use --docker on a trusted development host")
    with TemporaryDirectory() as temp, disposable() as url:
        migrate(url, "upgrade", "head")
        path = Path(temp) / "scope"
        artifacts = Path(temp) / "artifacts"
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("RESOLVEOS_", "GROQ_", "OPENAI_", "GITHUB_"))
        }
        env.update(DATABASE_URL=url, RESOLVEOS_ARTIFACTS=str(artifacts))
        for stage in STAGES:
            child = subprocess.run(
                [sys.executable, "-m", "evaluation_fixtures.engineering.restart", stage, str(path)],
                env=env,
                timeout=135,
            )
            if child.returncode != (0 if stage == "check" else 73):
                raise RuntimeError(f"Failed drill at {stage}")
            print("verified", stage, flush=True)
        assert len(list(artifacts.glob("*/*/result.json"))) == 2
        assert sum(p.is_dir() for p in artifacts.iterdir()) == 2
        assert digest(snapshot()) == BASE


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] in STAGES:
        asyncio.run(worker(os.environ["DATABASE_URL"], sys.argv[1], Path(sys.argv[2])))
    else:
        main()
