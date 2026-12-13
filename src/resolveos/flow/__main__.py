"""Trusted native operator entry point."""

import argparse
import asyncio
import json
import logging
import signal
import sys
from typing import Any
from uuid import UUID

from pydantic import RootModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from resolveos.core.config import DatabaseSettings
from resolveos.core.errors import Failure
from resolveos.memory.store import Store

from .contracts import Command, Inspect, Settings
from .pulse import observe
from .service import execute
from .views import inspect, notifications
from .worker import Worker


async def run(worker: Worker, args: argparse.Namespace) -> int:
    async with observe(worker):
        return await consume(worker, args)


async def consume(worker: Worker, args: argparse.Namespace) -> int:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    cfg = worker.cfg
    count = 0
    while not stop.is_set() and (args.serve or count < args.limit):
        n = cfg.concurrency if args.serve else min(args.limit - count, cfg.concurrency)
        tasks = [asyncio.create_task(worker.once()) for _ in range(n)]
        closing = asyncio.create_task(stop.wait())
        try:
            batch = asyncio.gather(*tasks)
            items: list[asyncio.Future[Any]] = [batch, closing]
            await asyncio.wait(items, return_when=asyncio.FIRST_COMPLETED)
            if stop.is_set():
                try:
                    await asyncio.wait_for(batch, cfg.grace)
                except TimeoutError:
                    break
            processed = sum(await batch)
            count += processed
        finally:
            closing.cancel()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, closing, return_exceptions=True)
        if args.once or not processed and args.drain:
            break
        if not processed:
            try:
                await asyncio.wait_for(stop.wait(), cfg.poll)
            except TimeoutError:
                pass
    return count


async def main(args: argparse.Namespace) -> object:
    url = DatabaseSettings().database_url.get_secret_value()
    engine = create_async_engine(
        url,
        hide_parameters=True,
        pool_size=10,
        max_overflow=2,
        pool_timeout=5,
        connect_args={"timeout": 4, "command_timeout": 10},
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        if args.view or args.command or getattr(args, "isolated", None):
            if not args.issue or not args.actor:
                raise Failure(422, "issue_and_actor_required")
            store = Store(sessions, args.org, args.actor, args.issue)
            if getattr(args, "isolated", None):
                from .isolated import launch

                return await launch(store, args.isolated)
            if args.command:
                return await execute(
                    store, RootModel[Command].model_validate_json(sys.stdin.read(65537)).root
                )
            if args.view == "notifications":
                async with store.transaction("inbox") as u:
                    return await notifications(u.db, u.access, args.limit, args.offset, u.issue)
            return await inspect(
                store, Inspect(view=args.view, limit=args.limit, offset=args.offset)
            )
        return {"processed": await run(Worker(sessions, args.org, url, Settings()), args)}
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", type=UUID, required=True)
    parser.add_argument("--actor", type=UUID)
    parser.add_argument("--issue", type=UUID)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--offset", type=int, default=0)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("once", "drain", "serve", "command"):
        mode.add_argument("--" + name, action="store_true")
    mode.add_argument("--view")
    mode.add_argument(
        "--isolated",
        metavar="APPROVED_CANDIDATE_SHA256",
        help="Run the human-approved live candidate once in the disposable CRM harness",
    )
    args = parser.parse_args()
    if not 1 <= args.limit <= 100 or not 0 <= args.offset <= 100000:
        parser.error("invalid bounds")
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("resolveos.flow").setLevel(logging.INFO)
    try:
        print(json.dumps(asyncio.run(main(args)), default=str))
    except Failure as exc:
        sys.exit(exc.code)
    except (SQLAlchemyError, ValidationError, OSError, ExceptionGroup):
        sys.exit("configuration, input or database error")
