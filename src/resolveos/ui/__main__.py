"""Run locally with python -m resolveos.ui."""

import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import uvicorn
from fastapi import FastAPI, Request
from nicegui import app, ui
from starlette.responses import RedirectResponse

from .auth import install
from .client import API, COOKIE, Broker, Problem
from .conversation import conversation, timeline
from .issues import create, listing, overview, tabs
from .parts import box, empty, label, link
from .security import Boundary
from .shell import PAGES, Poll, allowed, chrome


def make(port: int, api_port: int, demo: bool) -> FastAPI:
    broker = Broker(api_port)

    @asynccontextmanager
    async def life(_: FastAPI) -> AsyncIterator[None]:
        async with broker.http:
            yield

    server = FastAPI(openapi_url=None, lifespan=life)
    server.add_middleware(Boundary, broker=broker, port=port)
    install(server, broker)

    @ui.page("/")
    @ui.page("/{section}")
    @ui.page("/{section}/{issue}")
    async def page(
        request: Request, section: str = "overview", issue: str = ""
    ) -> RedirectResponse | None:
        key = request.cookies.get(COOKIE, "")
        if not broker.current(key):
            return RedirectResponse("/login", 303)
        if section not in PAGES:
            return RedirectResponse("/", 303)
        ui.add_head_html(
            '<script src="/theme.js"></script><link href="/design.css" rel="stylesheet">'
        )
        with box("content") as loader:
            label("Opening workspace…", "muted").props("role=status")
            box("skeleton")
            box("skeleton")
        await ui.context.client.connected()
        try:
            profile = await broker.profile(key)
            selected = request.query_params.get("org")
            membership = next(
                (
                    m
                    for m in profile.memberships
                    if not selected or str(m.organization_id) == selected
                ),
                None,
            )
            if not membership:
                loader.clear()
                with loader:
                    empty("Membership required", "Ask an administrator for workspace access.")
                    if profile.memberships:
                        link("My workspace", "/")
                    session = broker.current(key)
                    if session:
                        with ui.element("form").props('action="/logout" method=post'):
                            ui.element("input").props(
                                f"type=hidden name=nonce value={session.csrf}"
                            )
                            ui.button("Sign out").props("type=submit")
                return None
            api = API(broker, key, profile, membership.organization_id, membership.role.value)
            api.directory = await api.fetch("workspace")
            if loader.is_deleted or not ui.context.client.has_socket_connection:
                return None
            loader.delete()
            if not allowed(api, section):
                raise Problem(403)
            main, time, unread = chrome(api, section, issue, demo)
            poll = Poll(api, time, unread)
            if issue:
                try:
                    issue = str(UUID(issue))
                except ValueError:
                    raise Problem(404) from None
            with main:
                if section == "overview":
                    await overview(api)
                elif section == "new":
                    create(api)
                elif (
                    section == "issues"
                    or section
                    in {
                        "conversation",
                        "timeline",
                        "product",
                        "engineering",
                        "tracking",
                        "knowledge",
                    }
                    and not issue
                ):
                    await listing(api, section)
                else:
                    item = {}
                    if issue:
                        result = await api.fetch("workspace/issues", issue=issue)
                        if not result["items"]:
                            raise Problem(404)
                        item = result["items"][0]
                        tabs(api, section, item)
                    if section == "conversation":
                        await conversation(api, item, poll, demo)
                    elif section == "timeline":
                        await timeline(api, item)
                    else:
                        from .views import show

                        await show(section, api, item, request.query_params)
        except Problem as exc:
            if exc.status == 401:
                ui.navigate.to("/login?expired=1")
            else:
                if not loader.is_deleted:
                    loader.delete()
                with box("content"):
                    empty("Workspace unavailable", exc.message, "info")
                    link("Return to overview", "/")
        return None

    ui.run_with(
        server,
        title="ResolveOS",
        favicon="/mark.svg",
        tailwind=False,
        show_welcome_message=False,
        on_air=None,
        message_history_length=30,
    )
    app.config.socket_io_js_transports = ["websocket"]
    return server


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--api-port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(
        make(args.port, args.api_port, args.demo),
        host="127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
