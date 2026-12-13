"""Open the existing synthetic Studio with private loopback servers and an optional tour."""

import argparse
import asyncio
import json
import os
import re
import secrets
import socket
import subprocess
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from uuid import UUID

import uvicorn
from fastapi import FastAPI
from playwright.async_api import Page, async_playwright
from pydantic import SecretStr

from resolveos.agent.gateway import Config
from resolveos.core.config import Settings
from resolveos.engineering.target import destination
from resolveos.flow.contracts import Settings as Flow
from resolveos.main import create_app
from resolveos.ui.__main__ import make

from .operator import ROOT, configure, local

STUDIO = ROOT / "studio"
PROFILES = {
    "admin": ("admin", "Admin"),
    "engineer": ("engineer", "Engineer"),
    "requester": ("owner", "Requester"),
    "stakeholder": ("stake", "Stakeholder"),
    "peer": ("peer", "Requester"),
}
HOST = "127.0.0.1"
BUG = "Collection dashboard discrepancy"
PRODUCT = "Improve agent productivity"
CONFLICT = "Customer download access"

# Use the provisioned instance's semantic keys. The seed order can change.
STOPS = (
    (
        "Workspace",
        "Start with the review queue and the issues that need a human decision.",
        "/overview",
        "Needs attention",
    ),
    (
        "Report a problem",
        "See what a requester can submit. Leave the form unsent during the tour.",
        "/new",
        "Create issue",
    ),
    (
        "Investigate a discrepancy",
        "Read the original collection report and follow its timeline.",
        "/conversation/{bug}",
        "Issue conversation",
    ),
    (
        "Inspect the failed edit",
        "Find the pending and refunded payments the first edit missed.",
        "/engineering/{bug}?attempt=1",
        "Protected verification",
    ),
    (
        "Compare the correction",
        "Check the protected results, provenance and diff for the supplied fix.",
        "/engineering/{bug}?attempt=2",
        "8 passed",
    ),
    (
        "Compare requirements",
        "Open the revision history and compare the two productivity proposals.",
        "/product/{product}",
        "Success measures",
    ),
    (
        "Resolve conflicting needs",
        "See how competing download permissions are recorded.",
        "/product/{conflict}",
        "Conflicting requirements",
    ),
    (
        "Track delivery",
        "Follow the approved requirement to its engineering tickets and dependencies.",
        "/tracking/{product}",
        "Engineering tickets",
    ),
    (
        "Explain the evidence",
        "Distinguish recorded measurements from current provider availability.",
        "/evaluations",
        "ResolveBench",
    ),
)


def guide(origin: str, issues: dict[str, str]) -> str:
    ids = dict(
        bug=UUID(issues[BUG]), product=UUID(issues[PRODUCT]), conflict=UUID(issues[CONFLICT])
    )
    links = []
    for index, (title, detail, path, _) in enumerate(STOPS, 1):
        target = escape(origin + path.format(**ids))
        links.append(
            f'<a href="{target}" target="_blank" rel="noopener noreferrer">'
            f"<span>{index:02}</span><strong>{escape(title)}</strong>"
            f"<small>{escape(detail)}</small></a>"
        )
    return (
        Path(__file__)
        .with_name("showcase.html")
        .read_text(encoding="utf-8")
        .replace("<!-- routes -->", "".join(links))
    )


def ensure_database() -> None:
    """Only restart a stopped DB belonging to this checkout. Never provision or reseed."""
    port = local("postgres").port
    if not port:
        raise SystemExit("Missing Studio database port.")

    def listening() -> bool:
        with socket.socket() as probe:
            probe.settimeout(1)
            return probe.connect_ex((HOST, port)) == 0

    if listening():
        return
    config = str(Path("compose.yaml").resolve())
    ids = subprocess.check_output(
        [
            "docker",
            "ps",
            "-aq",
            "--filter",
            "status=exited",
            "--filter",
            "label=com.docker.compose.service=db",
            "--filter",
            f"label=com.docker.compose.project.config_files={config}",
        ],
        text=True,
        timeout=12,
    ).split()
    if len(ids) != 1 or not re.fullmatch("[a-f0-9]{12,64}", ids[0]):
        raise SystemExit("Start the Studio PostgreSQL service for this checkout first.")
    subprocess.run(["docker", "start", ids[0]], check=True, timeout=45, stdout=subprocess.DEVNULL)
    for _ in range(60):
        status = subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.Health.Status}}", ids[0]],
            text=True,
            timeout=5,
        )
        if status.strip() == "healthy" and listening():
            return
        time.sleep(1)
    raise SystemExit("The Studio database did not become ready.")


@asynccontextmanager
async def serve(app: FastAPI, listener: socket.socket) -> AsyncIterator[None]:
    config = uvicorn.Config(
        app,
        access_log=False,
        log_level="warning",
        proxy_headers=False,
        timeout_graceful_shutdown=8,
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(40):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Server stopped before startup")
                await asyncio.sleep(0.05)
        yield
    finally:
        server.should_exit = True
        await task


async def verify(index: Page) -> None:
    """Follow every presenter link through the real authenticated UI without writing."""
    errors: list[str] = []
    index.context.on("weberror", lambda _: errors.append("browser error"))
    for number, (title, _, _, expected) in enumerate(STOPS):
        async with index.context.expect_page() as opened:
            await index.locator("a").nth(number).click()
        page = await opened.value
        await page.get_by_text(expected, exact=False).first.wait_for(timeout=15000)
        await page.evaluate("document.fonts.ready")
        if errors or not await page.evaluate("document.documentElement.scrollWidth <= innerWidth"):
            raise SystemExit(f"Check the layout or browser errors on {title}.")
        # Leave the workspace before closing the tab so its websocket can disconnect.
        await page.goto("about:blank")
        await page.close()
        print(f"Checked {title}")


async def open_guide(page: Page, html: str) -> Page:
    # A new blank tab inherits the Studio origin for Strict cookies. The
    # index lives only in this browser and contains no login information.
    async with page.expect_popup() as opened:
        await page.evaluate("() => { window.open('about:blank', '_blank') }")
    index = await opened.value
    await index.evaluate("window.opener = null")
    await index.set_content(html)
    await page.goto("about:blank")
    await page.close()
    await index.bring_to_front()
    return index


async def sign_in(page: Page, origin: str, folder: Path, profile: str) -> None:
    key, role = PROFILES[profile]
    account = json.loads((folder / "accounts.json").read_bytes())[key]
    if not re.fullmatch(r"http://127\.0\.0\.1:\d+", origin):
        raise SystemExit("Expected a local Studio origin.")
    await page.goto(origin + "/login")
    if page.url != origin + "/login" or account["email"] != f"{key}@studio.example.org":
        raise SystemExit("The local Studio sign-in did not match the expected profile.")
    await page.fill("#email", account["email"])
    await page.fill("#password", account["password"])
    await page.locator("button[type=submit]").click()
    await page.get_by_text(f"Northstar Collections · {role} workspace").wait_for()
    await page.get_by_text("Needs attention", exact=True).wait_for()


async def present(origin: str, html: str | None, check: bool, profile: str | None) -> None:
    async with async_playwright() as driver:
        print("Starting Chrome for the local Studio...")
        browser = await driver.chromium.launch(
            channel="chrome", headless=check, args=["--start-maximized"] if not check else []
        )
        try:
            context = await browser.new_context(
                no_viewport=not check,
                viewport={"width": 1440, "height": 900} if check else None,
                reduced_motion="reduce",
            )
            page = await context.new_page()
            page.set_default_timeout(30000)
            if profile is None:
                await page.goto(origin + "/login")
                await page.locator("#password").wait_for()
            else:
                print(f"Signing in as the synthetic Studio {profile}...")
                await sign_in(page, origin, STUDIO, profile)
            if check:
                await page.wait_for_load_state("networkidle")
                await page.evaluate("document.fonts.ready")
            if html is not None:
                index = await open_guide(page, html)
                if check:
                    await verify(index)
            elif check:
                await page.goto("about:blank")
                await page.close()
                print("Checked the Studio dashboard." if profile else "Checked the sign-in page.")
            if check:
                await context.close()
                return
            print("ResolveOS is open. Close the Studio Chrome window to finish.")
            finished = asyncio.Event()
            browser.on("disconnected", lambda _: finished.set())

            def track(tab: Page) -> None:
                tab.on("close", lambda _: None if context.pages else finished.set())

            context.on("page", track)
            for tab in context.pages:
                track(tab)
            if context.pages and browser.is_connected():
                await finished.wait()
        finally:
            await browser.close()


@asynccontextmanager
async def servers(folder: Path) -> AsyncIterator[tuple[str, dict[str, str]]]:
    info = json.loads((folder / "instance.json").read_bytes())
    if not re.fullmatch(r"resolveos_ui_[a-f0-9]{16}", info["name"]):
        raise SystemExit("Expected a synthetic Studio database.")
    configure(UUID(info["org"]), folder)
    if Config().provider != "disabled" or Flow().resume or Flow().remote or destination().enabled:
        raise SystemExit("Studio requires disabled inference, resume and publication.")
    await asyncio.to_thread(ensure_database)
    settings = Settings(
        database_url=SecretStr(local(info["name"]).render_as_string(hide_password=False)),
        jwt_secret=SecretStr(secrets.token_hex(32)),
        jwt_minutes=60,
        debug=False,
        log_level="WARNING",
    )
    # Keep both ports bound for the entire sign-in. Never send credentials to
    # an existing service on a well-known port or to an external origin.
    with socket.socket() as api, socket.socket() as ui:
        for sock in (api, ui):
            if os.name == "nt":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((HOST, 0))
        api_port, ui_port = api.getsockname()[1], ui.getsockname()[1]
        origin = f"http://{HOST}:{ui_port}"
        async with (
            serve(create_app(settings), api),
            serve(make(ui_port, api_port, demo=True), ui),
        ):
            yield origin, info["issues"]


async def run(check: bool, *, workspace: bool = False, profile: str | None = "admin") -> None:
    async with servers(STUDIO) as (origin, issues):
        session = present(origin, None if workspace else guide(origin, issues), check, profile)
        if os.name == "nt":
            # Chrome can reset a speculative socket during sign-in. On Windows the
            # proactor can leave that socket attached to the server at shutdown.
            # Keep servers on a selector and Playwright's subprocess on its own loop.
            await asyncio.to_thread(asyncio.run, session)
        else:
            await session


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", action="store_true", help="Open the dashboard directly")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--role", choices=PROFILES, default="admin")
    mode.add_argument("--login", action="store_true")
    parser.add_argument(
        "--check", action="store_true", help="Verify the selected view in headless Chrome"
    )
    args = parser.parse_args()
    if not all((STUDIO / f).is_file() for f in ("accounts.json", "instance.json")):
        raise SystemExit("Create the Studio once using docs/guides/INSTALLATION.md.")
    try:
        asyncio.run(
            run(
                args.check,
                workspace=args.workspace or args.login or args.role != "admin",
                profile=None if args.login else args.role,
            ),
            loop_factory=asyncio.SelectorEventLoop if os.name == "nt" else None,
        )
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        raise SystemExit(f"Studio stopped ({type(exc).__name__}). Check the setup guide.") from None
