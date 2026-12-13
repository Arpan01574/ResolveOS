"""Chrome against the explicit synthetic instance. Never save cookies or credentials."""

import argparse
import json
import os
from contextlib import closing
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(".local-tools/ui")
BASE = "http://127.0.0.1:" + str(int(os.getenv("RESOLVEOS_DEMO_UI_PORT", "8080")))
API = "http://127.0.0.1:" + str(int(os.getenv("RESOLVEOS_DEMO_API_PORT", "8000"))) + "/api/v1/"
SHOTS = ROOT / "screens"
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}


def wait(page, text):
    page.get_by_text(text, exact=False).first.wait_for(state="visible", timeout=12000)


def click(page, title):
    page.get_by_role("button", name=title, exact=True).first.click()


def form(page, title, reason):
    modal = page.locator(".q-dialog")
    modal.locator("textarea").fill(reason)
    click(modal, title)


def settle(page):
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(240)
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), page.url.split("?")[0]


class Demo:
    def __init__(self, browser, instance):
        self.browser = browser
        folder = ROOT / instance
        self.info = json.loads((folder / "instance.json").read_text())
        assert self.info["name"].startswith("resolveos_ui_")
        self.accounts = json.loads((folder / "accounts.json").read_text())
        self.ids = list(self.info["issues"].values())
        self.org = "organizations/" + self.info["org"] + "/"
        self.errors = []

    def login(self, role, viewport=DESKTOP):
        page = self.browser.new_context(viewport=viewport, reduced_motion="reduce").new_page()
        page.set_default_timeout(9000)
        page.on("pageerror", lambda error: self.errors.append(error.name))
        page.goto(BASE + "/login")
        credentials = self.accounts[role]
        page.fill("#email", credentials["email"])
        page.fill("#password", credentials["password"])
        start = perf_counter()
        page.locator("button[type=submit]").click()
        role_name = {
            "owner": "Requester",
            "stake": "Stakeholder",
            "engineer": "Engineer",
            "admin": "Admin",
            "peer": "Requester",
        }[role]
        wait(page, "Northstar Collections · " + role_name + " workspace")
        print("Authenticated", role, round(1000 * (perf_counter() - start)), "ms", flush=True)
        session = next(c for c in page.context.cookies() if c["name"] == "resolve_session")
        assert session["httpOnly"] and session["sameSite"] == "Strict"
        assert "resolve_session" not in page.evaluate("document.cookie")
        assert "access_token" not in page.content()
        return page

    def go(self, page, section, i=None, query=""):
        page.goto(BASE + "/" + section + ("/" + self.ids[i] if i is not None else "") + query)

    def server(self, role):
        c = httpx.Client(base_url=API, trust_env=False, timeout=12)
        r = c.post("auth/login", json=self.accounts[role])
        assert r.status_code == 200, r.status_code
        c.headers["Authorization"] = "Bearer " + r.json()["access_token"]
        return c

    def security(self, admin, owner, stake, engineer):
        guest = self.browser.new_page()
        self.go(guest, "operations")
        assert guest.url.endswith("/login")
        guest.fill("#email", "invalid@studio.example.org")
        guest.fill("#password", "invalid-login-1")
        guest.locator("button[type=submit]").click()
        wait(guest, "Check your email")
        guest.close()
        for page in (owner, stake):
            assert not page.locator("nav a[aria-label=Engineering]").count()
            self.go(page, "engineering", 6)
            wait(page, "Workspace unavailable")
            assert "Unified diff" not in page.locator("body").inner_text()
        self.go(engineer, "operations")
        wait(engineer, "Workspace unavailable")
        self.go(stake, "product", 2)
        wait(stake, "No accessible document")
        self.go(stake, "product", 3)
        wait(stake, "Decision history")
        assert stake.get_by_role("button", name="Approve", exact=True).count() == 1
        self.go(engineer, "engineering", 6, "?attempt=2")
        wait(engineer, "Unified diff")
        wait(engineer, "Approve candidate")
        with closing(self.server("admin")) as staff, closing(self.server("owner")) as limited:
            root = self.org + "issues/" + self.ids[6] + "/agent/runs/"
            rid = staff.get(root.rstrip("/")).json()["id"]
            packet = staff.get(root + rid + "/engineering").json()
            assert [r["outcome"] for r in packet["receipts"]] == ["REPRODUCED", "FAILED", "PASSED"]
            pending = packet["pending"]
            path = root + rid + "/interrupts/" + pending["id"] + "/respond?resume=false"
            result = limited.post(
                path,
                json=dict(
                    response="Synthetic authority test",
                    binding=pending["binding"],
                    choice="APPROVE",
                ),
            )
            assert result.status_code == 403
            assert staff.get(root + rid + "/engineering").json()["pending"] == pending
        self.go(admin, "overview")
        wait(admin, "Needs attention")
        print(
            "A D I J · Auth, technical denial, disabled inference, roles and disclosure passed",
            flush=True,
        )

    def create(self, page):
        self.go(page, "new")
        wait(page, "Create issue")
        click(page, "Create issue")
        wait(page, "Describe the issue")
        title = "Intake verification " + uuid4().hex[:8]
        page.locator(".content input").first.fill(title)
        unsafe = "Display <b>literal</b> and [text](javascript:void(0))"
        page.locator(".content textarea").first.fill(unsafe)
        page.get_by_role("button", name="Create issue", exact=True).evaluate(
            "b=>{b.click();b.click()}"
        )
        wait(page, "Issue conversation")
        wait(page, unsafe)
        assert not page.locator(".feed b,.feed a").count()
        draft = page.locator("textarea").last
        draft.fill("Additional context")
        draft.press("Shift+Enter")
        draft.press_sequentially("Annual report")
        draft.press("Enter")
        wait(page, "Annual report")
        page.reload()
        wait(page, "Annual report")
        assert page.locator(".feed").inner_text().count("Annual report") == 1
        click(page, "Toggle inspector")
        page.locator(".work.closed").wait_for()
        click(page, "Toggle inspector")
        self.go(page, "issues")
        wait(page, "Apply")
        page.locator("input").first.fill(title)
        click(page, "Apply")
        wait(page, "1 issue · Your access")
        page.locator("a.line").filter(has_text=title).click()
        wait(page, "Annual report")
        with closing(self.server("admin")) as other:
            path = self.org + "issues/" + page.url.split("?")[0].rsplit("/", 1)[1] + "/messages"
            for n in range(12):
                assert (
                    other.post(path, json={"content": f"Follow-up message {n}"}).status_code == 201
                )
            page.reload()
            wait(page, "Follow-up message 11")
            feed = page.locator(".feed")
            assert feed.evaluate("el=>{el.scrollTop=80;return el.scrollTop===80}")
            page.locator("textarea").last.fill("Keep this unsent draft")
            assert (
                other.post(path, json={"content": "New message while reading"}).status_code == 201
            )
            page.get_by_text("Jump to new messages", exact=True).wait_for(timeout=26000)
            assert abs(feed.evaluate("el=>el.scrollTop") - 80) < 2
            assert page.locator("textarea").last.input_value() == "Keep this unsent draft"
            click(page, "Jump to new messages")
            page.wait_for_function(
                "()=>{const e=document.querySelector('.feed');return e.scrollHeight-e.scrollTop-e.clientHeight<3}"
            )
        print(
            "B · Required fields, persisted intake, safe text, composer and filters passed",
            flush=True,
        )

    def clarify(self, page):
        self.go(page, "conversation", 5)
        wait(page, "Issue conversation")
        if page.get_by_text("Save answer", exact=True).count():
            page.locator(".callout textarea").fill("Last Monday through Friday, inclusive.")
            click(page, "Save answer")
            wait(page, "Last Monday through Friday")
        page.reload()
        wait(page, "Last Monday through Friday")
        assert page.locator(".feed").inner_text().count("Last Monday through Friday") == 1
        assert not page.get_by_text("Save answer", exact=True).count()
        print("C · Answer recorded once and persisted without model continuation", flush=True)

    def decide(self, page):
        self.go(page, "product", 0)
        wait(page, "Success measures")
        page.get_by_text("Compare to v2", exact=True).click()
        wait(page, "Changes · v1")
        self.go(page, "product", 1)
        wait(page, "Conflicting requirements")
        if page.get_by_text("Choose this position", exact=True).count():
            page.locator(".comparison .inset").filter(
                has_text="their assigned customers"
            ).get_by_text("Choose this position", exact=True).click()
            d = page.locator(".q-dialog")
            d.locator("textarea").fill("Allow assigned-only report downloads")
            d.locator("input").fill("Preserve assignment boundaries for downloads")
            click(d, "Create revision")
            wait(page, "Revision 2")
        wait(page, "Resolved")
        self.go(page, "product", 2)
        wait(page, "Decision history")
        old = page.context.new_page()
        old.set_default_timeout(9000)
        self.go(old, "product", 2)
        wait(old, "Decision history")
        click(old, "Reject")
        click(page, "Approve")
        form(page, "Approve", "Scoped reporting pilot accepted")
        wait(page, "Approved")
        form(old, "Reject", "This decision should now be stale")
        old.locator(".q-notification").filter(has_text="record changed").first.wait_for()
        old.close()
        page.reload()
        wait(page, "Scoped reporting pilot accepted")
        assert not page.get_by_text("This decision should now be stale").count()
        print(
            "E F · Revision comparison, conflict resolution, exact approval and stale rejection passed",
            flush=True,
        )

    def ownership(self, admin, owner, engineer):
        self.go(engineer, "tracking", 0)
        wait(engineer, "Ticket dependency")
        wait(engineer, "Requires Assigned report service")
        self.go(engineer, "notifications")
        wait(engineer, "Mark read")
        before = engineer.get_by_text("Mark read", exact=True).count()
        click(engineer, "Mark read")
        engineer.wait_for_function(
            "count=>[...document.querySelectorAll('button')].filter(b=>b.innerText.includes('Mark read')).length===count",
            arg=before - 1,
        )
        self.go(owner, "tracking", 4)
        wait(owner, "Submit validation")
        owner.locator(".q-select").first.click()
        owner.get_by_role("option", name="Resolved", exact=True).click()
        click(owner, "Submit validation")
        form(owner, "Confirm validation", "The guide reproduced the selected period totals")
        wait(owner, "Requester response")
        self.go(admin, "tracking", 4)
        wait(admin, "Eligible for closure")
        click(admin, "Close issue")
        form(admin, "Close issue", "Delivery confirmed by the requester")
        wait(admin, "Reopen issue")
        self.go(owner, "tracking", 4)
        wait(owner, "Reopen issue")
        click(owner, "Reopen issue")
        form(owner, "Reopen issue", "A new reporting period requires investigation")
        wait(owner, "Cycle 2")
        wait(owner, "Reopened")
        click(owner, "Account")
        click(owner, "Sign out")
        owner.wait_for_url(BASE + "/login")
        self.go(owner, "overview")
        assert owner.url.endswith("/login")
        self.go(admin, "overview")
        wait(admin, "Welcome, Maya")
        print(
            "G H · Private inbox, dependencies, acceptance, closure, reopening and logout isolation passed",
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["exercise", "capture", "measure"])
    parser.add_argument("--instance", choices=["preview", "studio"], default="preview")
    parser.add_argument("--channel", default="chrome", choices=["chrome", "msedge", "chromium"])
    parser.add_argument("--only", choices=["security", "create", "clarify", "decide", "ownership"])
    args = parser.parse_args()
    if args.command != "capture" and args.instance != "preview":
        parser.error("Mutations require the disposable preview")
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=args.channel, headless=True)
        print("Browser", browser.version, flush=True)
        d = Demo(browser, args.instance)
        if args.command == "exercise":
            admin = d.login("admin")
            for step in ("security", "create", "clarify", "decide", "ownership"):
                if args.only and args.only != step:
                    continue
                if step == "security":
                    owner, stake, engineer = (
                        d.login(role) for role in ("owner", "stake", "engineer")
                    )
                    d.security(admin, owner, stake, engineer)
                elif step == "ownership":
                    if args.only:
                        owner, engineer = d.login("owner"), d.login("engineer")
                    d.ownership(admin, owner, engineer)
                else:
                    getattr(d, step)(admin)
        else:
            from .visual import capture, measure

            (capture if args.command == "capture" else measure)(d)
        assert not d.errors, d.errors
        browser.close()


if __name__ == "__main__":
    main()
