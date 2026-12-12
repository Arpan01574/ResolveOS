"""Held-out message retrieval through the same typed agent tool, with actual local embeddings."""

import asyncio
import json
from time import perf_counter
from uuid import uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from evaluation_fixtures.memory.runner import setup
from resolveos.agent.contracts import Call, Limits
from resolveos.agent.service import Lifecycle, bound, get_run
from resolveos.memory.manager import MemoryManager
from resolveos.services.issues import reply
from tests.disposable import disposable, migrate

# Each issue reply is the sole labelled source for one question.
PAIRS = [
    ("Ledger import stopped at row LGR-876.", "LGR-876"),
    ("The reconciliation service reports ERR_BATCH_CLOSED.", "ERR_BATCH_CLOSED"),
    ("Calling the get_receipt function returns an empty payload.", "get_receipt"),
    (
        "Delayed deposits are displayed twice after refreshing.",
        "why do I see repeated bank transfers",
    ),
    ("The evening dialer disables outbound calls.", "when may we telephone clients"),
    (
        "Regional managers need activity durations by employee.",
        "how long does each worker spend on tasks",
    ),
    (
        "A manual correction reversed yesterday's settled payment.",
        "what happened to the money collected yesterday",
    ),
    ("Exported reports omit the final day of the month.", "last date missing from download"),
    ("The nightly CRM import skips archived accounts.", "why are archived CRM accounts skipped"),
    (
        "Backend reconciliation checks each row in audit_payments.",
        "which check uses audit_payments",
    ),
    ("Supervisors cannot view another branch's assignments.", "branch access"),
    ("Resetting account filters removed my saved search.", "saved search"),
]


async def evaluate(url):
    engine = create_async_engine(url, hide_parameters=True)
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        store, actors = await setup(factory)
        expected = []
        async with factory.begin() as db:
            for body, query in PAIRS:
                msg = await reply(db, actors[0], store.issue_id, body, uuid4())
                expected.append((str(msg.id), query))
        rid = await Lifecycle(store).create("retrieval", Limits())
        manager = MemoryManager(store)
        for _ in range(8):
            batch = await manager.index()
            if not batch.more:
                break
        report = {}
        async with store.transaction("heldout") as u:
            c = await bound(u, await get_run(u, rid), None)
            for mode in ("semantic", "hybrid", "auto"):
                ranks = []
                used = []
                start = perf_counter()
                for target, query in expected:
                    tool, args = c.authorize(
                        Call(
                            kind="CALL_TOOL",
                            tool="recall",
                            arguments=json.dumps(dict(query=query, mode=mode)),
                            expected="message",
                        )
                    )
                    obs = await tool.execute(c, args)
                    data = obs.data
                    if data["mode"] in ("semantic", "hybrid") and data["semantic"] != "complete":
                        raise RuntimeError("prepare local ONNX model and complete indexing")
                    ids = [h["id"] for h in data["hits"]]
                    ranks.append(ids.index(target) + 1 if target in ids else 0)
                    used.append(data["mode"])
                report[mode] = dict(
                    ranks=ranks,
                    selected=used,
                    recall3=round(sum(bool(r) for r in ranks) / len(ranks), 4),
                    mrr3=round(sum(1 / r for r in ranks if r) / len(ranks), 4),
                    ms=round((perf_counter() - start) * 1000, 1),
                )
        return report
    finally:
        await engine.dispose()


if __name__ == "__main__":
    with disposable() as url:
        migrate(url, "upgrade", "head")
        print(json.dumps(asyncio.run(evaluate(url))))
