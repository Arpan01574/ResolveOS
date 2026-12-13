"""Record a read-only studio tour after login. No saved authentication state."""

from time import monotonic
from uuid import uuid4

from playwright.sync_api import sync_playwright

from .browser import ROOT, Demo, settle, wait
from .visual import theme

SIZE = {"width": 1440, "height": 900}


def record(browser):
    demo = Demo(browser, "studio")
    # Two isolated logins without a screen recorder. Only the synthetic app is filmed.
    admin = demo.login("admin")
    engineer = demo.login("engineer")
    target = ROOT / "takes" / uuid4().hex
    target.mkdir(parents=True)
    context = browser.new_context(
        viewport=SIZE,
        record_video_dir=target,
        record_video_size=SIZE,
        storage_state=admin.context.storage_state(),
        reduced_motion="reduce",
    )
    page = context.new_page()
    page.set_default_timeout(15000)
    started = monotonic()

    def hold(seconds, caption):
        settle(page)
        assert "/login" not in page.url and not page.locator("input[type=password]").count()
        print(round(monotonic() - started, 1), caption, flush=True)
        page.wait_for_timeout(seconds * 1000)

    def show(section, index, ready, duration, query=""):
        demo.go(page, section, index, query)
        wait(page, ready)
        hold(duration, section + query)

    def focus(caption, duration):
        block = page.get_by_text(caption, exact=True).first
        block.wait_for()
        block.evaluate("el=>el.scrollIntoView({block:'center',behavior:'instant'})")
        hold(duration, caption)

    show("overview", None, "Needs attention", 12)
    show("new", None, "Create issue", 7)
    theme(page, "dark")
    show("conversation", 5, "Save answer", 15)
    show("timeline", 6, "Execution timeline", 9)
    show("engineering", 6, "Candidate history", 14)
    show("engineering", 6, "Unified diff", 12, "?attempt=1")
    focus("Unified diff", 8)
    show("engineering", 6, "Candidate history", 1)
    focus("Reflection", 12)
    show("engineering", 6, "Unified diff", 12, "?attempt=2")
    focus("Unified diff", 11)
    focus("Review & publication", 11)
    show("conversation", 7, "Intentional policy restriction", 14)
    theme(page, "light")
    show("product", 0, "Success measures", 14)
    focus("Proposed approach", 11)
    focus("Requirements", 10)
    focus("Success measures", 11)
    show("product", 0, "Changes · v1", 2, "?base=1")
    delta = page.get_by_text("Changes · v1").first
    delta.evaluate("el=>el.scrollIntoView({block:'center'})")
    hold(10, "compare")
    show("product", 1, "Conflicting requirements", 5)
    focus("Conflicting requirements", 12)
    show("approvals", None, "Your attention", 10)
    show("tracking", 0, "Ticket dependency", 9)
    focus("Blockers", 10)
    show("tracking", 4, "Delivery validation", 4)
    focus("Delivery validation", 11)
    show("knowledge", 0, "Source and applicability", 9)
    show("operations", None, "Job queue", 8)
    # Swap only authenticated cookies. No sign-in or password UI enters the take.
    context.add_cookies(engineer.context.cookies())
    show("notifications", None, "Mark read", 10)
    show("overview", None, "Engineer workspace", 8)
    context.close()
    print("Take", page.video.path(), flush=True)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            record(browser)
        finally:
            browser.close()
