"""Local operator only. The principal selector is not authentication."""

import argparse
import asyncio
import json
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from resolveos.core.config import DatabaseSettings
from resolveos.core.errors import Failure

from .context import Window
from .contracts import Kind, Proposal
from .embeddings import LOCAL, Unavailable, prepare
from .manager import Lesson, MemoryManager
from .sources import Query
from .store import Store


async def execute(args: argparse.Namespace) -> object:
    if args.action == "prepare":
        await asyncio.to_thread(prepare)
        vector = (await LOCAL.embed(["ResolveMemory smoke test"]))[0]
        return {"model": LOCAL.model, "dimension": len(vector)}
    engine = create_async_engine(
        DatabaseSettings().database_url.get_secret_value(),
        hide_parameters=True,
        connect_args={"timeout": 5, "command_timeout": 15, "server_settings": {"timezone": "0"}},
    )
    try:
        m = MemoryManager(
            Store(
                async_sessionmaker(engine, expire_on_commit=False), args.org, args.actor, args.issue
            )
        )
        match args.action:
            case "init":
                return await m.core.initialize()
            case "inspect":
                return await m.core.read()
            case "conflicts":
                return (await m.core.read()).conflicts
            case "history":
                return await m.core.history()
            case "add":
                return await m.core.propose(Proposal(kind=Kind(args.kind), body=args.value))
            case "ingest":
                return await m.archive.load_crm(args.name)
            case "index":
                return await m.index(rebuild=args.rebuild, offset=args.offset)
            case "evidence":
                return await m.evidence.get(args.ref)
            case "original":
                return await m.archive.original(args.ref)
            case "lesson":
                return await m.propose_lesson(Lesson(evidence_id=args.ref, takeaway=args.value))
            case "promote":
                return await m.promote(args.ref)
            case "context" | "compact":
                return await m.context(
                    Window(
                        query=args.value,
                        capacity=args.capacity,
                        output=args.output,
                        system=args.system,
                        tools=args.tools,
                    )
                )
            case "search":
                return await m.search(
                    Query(
                        query=args.value,
                        tier=args.tier,
                        mode=args.mode,
                        history=args.history,
                        limit=args.limit,
                    )
                )
            case _:
                raise Failure(422, "unknown_operation")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m resolveos.memory")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare")
    for action in (
        "init",
        "inspect",
        "add",
        "history",
        "conflicts",
        "ingest",
        "index",
        "search",
        "context",
        "compact",
        "evidence",
        "lesson",
        "promote",
        "original",
    ):
        sub = commands.add_parser(action)
        for flag in ("--org", "--actor", "--issue"):
            sub.add_argument(flag, type=UUID, required=True)
        if action in ("lesson", "promote", "original", "evidence"):
            sub.add_argument("--ref", type=UUID, required=True)
        if action in ("search", "context", "compact", "lesson", "add"):
            sub.add_argument("value")
        if action == "add":
            sub.add_argument("--kind", default="claim")
        if action == "index":
            sub.add_argument("--rebuild", action="store_true")
            sub.add_argument("--offset", type=int, default=0)
        if action == "ingest":
            sub.add_argument("--name", choices=["operations.md", "requests.md"], required=True)
        if action == "search":
            sub.add_argument("--tier", default="both")
            sub.add_argument("--mode", default="hybrid")
            sub.add_argument("--history", action="store_true")
            sub.add_argument("--limit", type=int, default=5)
        if action in ("context", "compact"):
            sub.add_argument("--capacity", type=int, default=8000 if action == "compact" else 16000)
            sub.add_argument("--output", type=int, default=2000)
            sub.add_argument("--system", type=int, default=1000)
            sub.add_argument("--tools", type=int, default=1500)
    args = parser.parse_args()
    try:
        result = asyncio.run(execute(args))
        print(
            json.dumps(
                result,
                default=lambda obj: (
                    obj.model_dump(mode="json") if isinstance(obj, BaseModel) else str(obj)
                ),
            )
        )
    except Failure as exc:
        parser.error(exc.code)
    except Unavailable as exc:
        parser.error(str(exc))
    except (ValueError, OSError) as exc:
        parser.error(type(exc).__name__)


if __name__ == "__main__":
    main()
