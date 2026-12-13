"""Capture real synthetic records and measure navigation to named content."""

import re
from contextlib import closing
from statistics import median
from time import perf_counter

from .browser import BASE, DESKTOP, PHONE, SHOTS, click, settle, wait

# Navigation targets refer only to the operator-created issue inventory.
PAGES = [
    ("overview", "overview", None, "", "Needs attention"),
    ("issues", "issues", None, "", "Search reports"),
    ("workspace", "conversation", 5, "", "Save answer"),
    ("timeline", "timeline", 6, "", "Execution timeline"),
    ("policy", "conversation", 7, "", "Intentional policy restriction"),
    ("engineering", "engineering", 6, "", "Candidate history"),
    ("diff", "engineering", 6, "?attempt=2", "Unified diff"),
    ("failed", "engineering", 6, "?attempt=1", "Unified diff"),
    ("prd", "product", 0, "", "Success measures"),
    ("comparison", "product", 0, "?base=1", "Changes · v1"),
    ("conflict", "product", 1, "", "Conflicting requirements"),
    ("approvals", "approvals", None, "", "Your attention"),
    ("tracking", "tracking", 0, "", "Engineering tickets"),
    ("knowledge", "knowledge", 0, "", "Source and applicability"),
    ("operations", "operations", None, "", "Job queue"),
    ("evaluations", "evaluations", None, "", "ResolveBench"),
    ("new", "new", None, "", "Create issue"),
]


def shot(page, key):
    settle(page)
    page.screenshot(path=SHOTS / (key + ".png"))


def theme(page, mode):
    click(page, "Change theme")
    page.get_by_text(mode.title(), exact=True).click()
    page.wait_for_function("v=>document.documentElement.dataset.theme===v", arg=mode)


def capture(d):
    SHOTS.mkdir(exist_ok=True, parents=True)
    signin = d.browser.new_page(viewport=DESKTOP)
    signin.goto(BASE + "/login")
    signin.keyboard.press("Tab")
    assert signin.locator("#email").evaluate("el=>el===document.activeElement")
    signin.keyboard.press("Tab")
    assert signin.locator("#password").evaluate("el=>el===document.activeElement")
    signin.locator("#password").blur()
    shot(signin, "login")
    signin.evaluate("appearance('dark')")
    shot(signin, "dark-login")
    signin.set_viewport_size(PHONE)
    signin.evaluate("appearance('light')")
    shot(signin, "mobile-login")
    signin.close()
    page = d.login("admin")
    engineer = d.login("engineer")
    print("K L · Capture and navigation in ms, light then dark", flush=True)
    for mode, prefix in [("light", ""), ("dark", "dark-")]:
        for key, section, index, query, text in PAGES:
            start = perf_counter()
            d.go(page, section, index, query)
            wait(page, text)
            ms = round((perf_counter() - start) * 1000)
            assert page.evaluate("document.documentElement.dataset.theme") == mode
            print(prefix + key, ms, flush=True)
            if key == "workspace":
                wait(page, "2 calls · 1 tool use")
            if key in {"diff", "failed"}:
                page.locator(".code").evaluate("el=>el.scrollIntoView({block:'center'})")
            if key == "knowledge":
                page.locator(".content input").first.fill("productivity")
                click(page, "Search")
                page.get_by_text(
                    re.compile(r"^(1 result|(?:[2-9]|1[0-5]) results) · Hybrid$")
                ).wait_for()
            if key == "comparison":
                page.get_by_text("Changes · v1").evaluate("el=>el.scrollIntoView({block:'center'})")
            shot(page, prefix + key)
        d.go(engineer, "notifications")
        wait(engineer, "Mark read")
        shot(engineer, prefix + "notifications")
        if mode == "light":
            theme(page, "dark")
            theme(engineer, "dark")
    page.set_viewport_size({"width": 1920, "height": 1080})
    d.go(page, "engineering", 6, "?attempt=2")
    wait(page, "Unified diff")
    shot(page, "wide-diff")
    page.set_viewport_size({"width": 1280, "height": 800})
    d.go(page, "overview")
    wait(page, "Needs attention")
    shot(page, "laptop")
    page.set_viewport_size({"width": 768, "height": 1024})
    d.go(page, "product", 0, "?base=1")
    wait(page, "Changes · v1")
    shot(page, "tablet")
    page.set_viewport_size(PHONE)
    shot(page, "mobile-comparison")
    d.go(page, "overview")
    wait(page, "Needs attention")
    theme(page, "light")
    shot(page, "mobile-overview")
    click(page, "Toggle navigation")
    page.locator("nav.rail").wait_for()
    shot(page, "mobile-menu")
    page.keyboard.press("Escape")
    page.locator("nav.rail").wait_for(state="hidden")
    for section, index, key, ready in [
        ("conversation", 5, "workspace", "Save answer"),
        ("product", 0, "prd", "Success measures"),
        ("product", 2, "approval", "Decision history"),
        ("engineering", 6, "diff", "Unified diff"),
    ]:
        d.go(page, section, index, "?attempt=2" if key == "diff" else "")
        wait(page, ready)
        if key == "prd":
            theme(page, "dark")
        if key == "approval":
            click(page, "Approve")
            page.locator(".q-dialog textarea").wait_for()
        if key == "diff":
            code = page.locator(".code")
            code.evaluate("el=>el.scrollIntoView({block:'center'})")
            assert code.evaluate("e=>{e.scrollLeft=24;return e.scrollLeft>0}")
            code.evaluate("el=>el.scrollLeft=0")
        shot(page, "mobile-" + key)
        if key == "approval":
            page.keyboard.press("Escape")
            page.locator(".q-dialog").wait_for(state="hidden")
    engineer.set_viewport_size(PHONE)
    shot(engineer, "mobile-notifications")
    print("Viewport, keyboard, reduced-motion and theme checks passed", flush=True)


def measure(d):
    page = d.login("peer")
    with closing(d.server("peer")) as api:
        path = d.org + "workspace/issues"
        count = api.get(path).json()["total"]
        for n in range(count, 125):
            r = api.post(
                d.org + "issues",
                json=dict(
                    title=f"Pagination sample {n:03}",
                    problem_statement="Synthetic bounded listing sample",
                ),
            )
            assert r.status_code == 201, r.status_code
        times = []
        for _ in range(12):
            start = perf_counter()
            data = api.get(path, params={"limit": 12}).json()
            times.append(round(1000 * (perf_counter() - start), 1))
            assert data["total"] >= 125 and len(data["items"]) == 12
        print(
            "Index GET ms, n=12 min median max", min(times), median(times), max(times), flush=True
        )
        start = perf_counter()
        d.go(page, "issues")
        wait(page, "Page 1")
        print(
            "First page of",
            data["total"],
            "visible reports, ms",
            round(1000 * (perf_counter() - start)),
            flush=True,
        )
        assert page.locator("a.line").count() == 12
        click(page, "Next")
        wait(page, "Page 2")
        assert page.locator("a.line").count() == 12
        page.locator("a.line").first.click()
        wait(page, "Issue conversation")
        settle(page)
        with closing(d.server("admin")) as staff:

            def total():
                return staff.get(d.org + "operations").json()["http_process"]["requests"]

            start = total()
            page.wait_for_timeout(36500)
            print(
                "Idle foreground conversation 36.5s, extra scoped requests",
                total() - start - 1,
                flush=True,
            )
