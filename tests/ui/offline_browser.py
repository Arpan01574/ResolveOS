"""Local Chrome and NiceGUI against a test application's own disposable API."""

import asyncio
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager

import uvicorn
from playwright.async_api import async_playwright


@asynccontextmanager
async def browser(ctx):
    assert ctx.config.environment == "testing"
    with socket.socket() as api, socket.socket() as ui:
        api.bind(("127.0.0.1", 0))
        ui.bind(("127.0.0.1", 0))
        port = ui.getsockname()[1]
        ui.close()
        base = f"http://127.0.0.1:{port}"
        server = uvicorn.Server(
            uvicorn.Config(
                ctx.client._transport.app, lifespan="off", log_config=None, access_log=False
            )
        )
        task = asyncio.create_task(server.serve(sockets=[api]))
        env = {
            k: v
            for k, v in os.environ.items()
            if k
            in {
                "PATH",
                "SYSTEMROOT",
                "SystemRoot",
                "TEMP",
                "TMP",
                "USERPROFILE",
                "LOCALAPPDATA",
                "APPDATA",
                "PYTHONPATH",
                "PYTHONUTF8",
            }
        }
        process = await asyncio.to_thread(
            subprocess.Popen,
            [
                sys.executable,
                "-B",
                "-m",
                "resolveos.ui",
                "--port",
                str(port),
                "--api-port",
                str(api.getsockname()[1]),
            ],
            env=env,
        )
        try:
            async with asyncio.timeout(28):
                while True:
                    if process.poll() is not None:
                        raise RuntimeError("ui exited")
                    try:
                        _, writer = await asyncio.open_connection("127.0.0.1", port)
                        writer.close()
                        await writer.wait_closed()
                        break
                    except OSError:
                        await asyncio.sleep(0.2)
            async with async_playwright() as p:
                chrome = await p.chromium.launch(
                    channel="chrome", headless=True, args=["--disable-background-networking"]
                )
                pages = {}

                async def visit(role, section):
                    if role not in pages:
                        page = await chrome.new_page(reduced_motion="reduce")
                        page.set_default_timeout(10000)
                        await page.route(
                            "**/*",
                            lambda route: (
                                route.continue_()
                                if route.request.url.startswith(base + "/")
                                else route.abort()
                            ),
                        )
                        await page.goto(base + "/login")
                        await page.fill("#email", ctx.users[role].email)
                        await page.fill("#password", ctx.password)
                        await page.locator("button[type=submit]").click()
                        await page.wait_for_url(lambda url: "/login" not in url)
                        pages[role] = page
                    page = pages[role]
                    await page.goto(base + "/" + section)
                    return page

                try:
                    yield visit
                finally:
                    await chrome.close()
        finally:
            process.terminate()
            await asyncio.to_thread(process.wait, 10)
            server.should_exit = True
            await task


async def confirm(page, title, button=None, reason="Synthetic inspection of the bound evidence"):
    print("browser", title, flush=True)
    try:
        await page.get_by_role("button", name=button or title, exact=True).first.click()
        modal = page.locator(".q-dialog")
        if reason:
            await modal.locator("textarea").fill(reason)
        async with page.expect_navigation(wait_until="domcontentloaded"):
            await modal.get_by_role("button", name=title, exact=True).click()
    except Exception:
        print("Visible controls", await page.get_by_role("button").all_text_contents())
        raise
