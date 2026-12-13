"""Trusted operator interface. Only smoke sends a synthetic opt-in evaluation request."""

import argparse
import asyncio
import json
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from resolveos.core.config import DatabaseSettings
from resolveos.core.errors import Failure
from resolveos.engineering.contracts import Objective
from resolveos.engineering.publication import publish
from resolveos.engineering.views import inspect_run
from resolveos.memory.manager import MemoryManager
from resolveos.memory.store import Store
from resolveos.product.contracts import Assignment, Release, Resolve, Target
from resolveos.product.governance import disclose
from resolveos.product.revisions import appoint, resolve
from resolveos.product.tickets import release
from resolveos.product.views import View
from resolveos.product.views import inspect as product_view

from .contracts import Answer
from .gateway import Config, OpenAI, Request, invoke, validate
from .readiness import authenticate, diagnostics
from .runtime import Runtime


async def execute(args: argparse.Namespace) -> object:
    cfg = Config()
    if args.command == "provider-check":
        if getattr(args, "authenticate", False):
            return await asyncio.to_thread(authenticate, cfg)
        try:
            if cfg.provider == "groq_free":
                cfg.require_groq(cfg.organization)
            else:
                cfg.require(cfg.organization)
        except Failure:
            return {"configured": False, "live": False, "diagnostics": diagnostics(cfg)}
        return {
            "configured": True,
            "provider": cfg.provider,
            "model": cfg.model,
            "live": cfg.live_eval_enabled,
            "diagnostics": diagnostics(cfg),
        }
    if args.command == "smoke":
        cfg.require(cfg.organization, live=True)
        request = Request(
            correlation=uuid4(),
            model=cfg.model,
            inputs='{"untrusted":{"objective":"Synthetic connectivity check. Escalate for operator review."},"tools":[]}',
            output=cfg.max_output_tokens,
            timeout=cfg.timeout_seconds,
        )
        price = cfg.price(request.estimate, request.output)
        if not price or not cfg.max_cost_per_run_usd or price > cfg.max_cost_per_run_usd:
            raise Failure(409, "smoke_budget")
        response = await invoke(OpenAI(cfg), request, cfg.context_window)
        return dict(
            kind=validate(response).action.kind, inputs=response.inputs, outputs=response.outputs
        )
    url = DatabaseSettings().database_url.get_secret_value()
    engine = create_async_engine(
        url, hide_parameters=True, connect_args={"server_settings": {"timezone": "0"}}
    )
    try:
        store = Store(
            async_sessionmaker(engine, expire_on_commit=False), args.org, args.actor, args.issue
        )
        agent = Runtime(store, url, cfg)
        match args.command:
            case "product":
                return await agent.resume(await agent.start(product=True))
            case "product-view":
                return await product_view(
                    store,
                    View.model_validate(
                        dict(
                            view=args.view,
                            number=args.number,
                            base=args.base,
                            key=args.key,
                            ticket=args.ticket,
                            source=args.source,
                        )
                    ),
                )
            case "product-assign":
                return await appoint(store, Assignment(reviewer=args.reviewer))
            case "product-resolve":
                return await resolve(
                    store,
                    Resolve.model_validate_json(
                        await asyncio.to_thread(input, "Resolution JSON > ")
                    ),
                )
            case "product-archive":
                from resolveos.product.governance import archive

                return await archive(
                    store,
                    Target.model_validate_json(
                        await asyncio.to_thread(input, "Approved snapshot JSON > ")
                    ),
                )
            case "product-disclose":
                await disclose(
                    store,
                    Target.model_validate_json(
                        await asyncio.to_thread(input, "Reviewed disclosure JSON > ")
                    ),
                )
                return {"status": "DISCLOSED"}
            case "product-release":
                return await release(
                    store,
                    Release.model_validate_json(await asyncio.to_thread(input, "Release JSON > ")),
                )
            case "engineer":
                objective = Objective.model_validate_json(
                    await asyncio.to_thread(input, "Objective JSON > ")
                )
                return await agent.resume(await agent.start(engineering=objective))
            case "engineering" | "attempts" | "verification" | "preview":
                details = await inspect_run(store, args.run_id)
                field = {
                    "attempts": "attempts",
                    "verification": "receipts",
                    "preview": "publication",
                }.get(args.command)
                return details.get(field) if field else details
            case "diff":
                return await inspect_run(store, args.run_id, args.attempt)
            case "publish" | "pr-status":
                return await publish(store, args.run_id, poll=args.command == "pr-status")
            case "index":
                reports = []
                for _ in range(8):
                    report = await MemoryManager(store).index()
                    reports.append(report.model_dump())
                    if not report.more or not report.indexed:
                        break
                return reports
            case "run":
                return await agent.resume(await agent.start())
            case "latest":
                return await agent.latest()
            case "events":
                return await agent.events(args.run_id, args.after)
            case "respond":
                if await agent.respond(
                    args.run_id,
                    args.interrupt,
                    Answer.model_validate_json(await asyncio.to_thread(input, "Answer JSON > ")),
                ):
                    return {"status": "RECORDED"}
                try:
                    return await agent.inspect(args.run_id)
                except Failure as exc:
                    if exc.status != 404:
                        raise
                    return await inspect_run(store, args.run_id)
            case "resume":
                return await agent.resume(args.run_id)
            case "cancel":
                await agent.cancel(args.run_id)
                return {"status": "CANCELLED"}
            case "inspect":
                return await agent.inspect(args.run_id)
            case _:
                raise Failure(422, "command")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m resolveos.agent")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("provider-check").add_argument(
        "--authenticate",
        action="store_true",
        help="Check a new Groq Free key once against the model catalog in this campaign",
    )
    sub.add_parser("smoke")
    for name in (
        "product",
        "product-view",
        "product-resolve",
        "product-release",
        "product-disclose",
        "product-archive",
        "product-assign",
        "run",
        "latest",
        "events",
        "inspect",
        "respond",
        "resume",
        "cancel",
        "index",
        "engineer",
        "engineering",
        "attempts",
        "verification",
        "diff",
        "preview",
        "publish",
        "pr-status",
    ):
        item = sub.add_parser(name)
        for arg in ("--actor", "--org", "--issue"):
            item.add_argument(arg, required=True, type=UUID)
        if name == "product-view":
            item.add_argument("view", nargs="?", default="status")
            item.add_argument("--number", type=int)
            item.add_argument("--base", type=int)
            item.add_argument("--key")
            item.add_argument("--ticket", type=UUID)
            item.add_argument("--source", type=UUID)
        if name == "product-assign":
            authority = item.add_mutually_exclusive_group(required=True)
            authority.add_argument("--reviewer", type=UUID)
            authority.add_argument("--revoke", action="store_true")
        if not name.startswith("product") and name not in ("run", "latest", "index", "engineer"):
            item.add_argument("run_id", type=UUID)
        if name == "diff":
            item.add_argument("attempt", type=UUID)
        if name == "respond":
            item.add_argument("interrupt", type=UUID)
        if name == "events":
            item.add_argument("--after", type=int, default=0)
    try:
        print(json.dumps(asyncio.run(execute(parser.parse_args())), default=str))
    except Failure as exc:
        parser.error(exc.code)
    except ValidationError:
        parser.error("invalid configuration or input")


if __name__ == "__main__":
    main()
