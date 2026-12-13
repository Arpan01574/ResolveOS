"""Responsive navigation and one reconciliation timer per connected page."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from nicegui import ui
from nicegui.element import Element

from .client import API, Problem
from .parts import badge, box, human, label, link, tool, url

NAV = {
    "Workspace": {
        "overview": ("Overview", "space_dashboard"),
        "issues": ("Issues", "inbox"),
        "conversation": ("AI workspace", "auto_awesome"),
    },
    "Delivery": {
        "engineering": ("Engineering", "code"),
        "product": ("Product", "description"),
        "approvals": ("Approvals", "task_alt"),
        "tracking": ("Ownership", "account_tree"),
    },
    "Intelligence": {
        "knowledge": ("Knowledge", "local_library"),
        "evaluations": ("Evaluations", "insights"),
    },
    "System": {
        "notifications": ("Notifications", "notifications_none"),
        "operations": ("Operations", "monitor_heart"),
    },
}
PAGES = {k: v for group in NAV.values() for k, v in group.items()} | {
    "new": ("New issue", "add"),
    "timeline": ("Timeline", "history"),
}


def allowed(api: API, k: str) -> bool:
    if k == "operations":
        return api.role == "ADMIN"
    return k != "engineering" or api.staff


def chrome(api: API, section: str, issue: str, demo: bool) -> tuple[Element, ui.label, ui.label]:
    session = api.broker.current(api.key)
    if not session:
        raise Problem(401)

    def toggle() -> None:
        ui.run_javascript("navToggle()")

    box("shade").on("click", toggle)
    with box("rail", "nav").props('aria-label="Workspace"'):
        with box("brand"):
            ui.element("img").props('src="/mark.svg" alt=""').classes("logo")
            label("ResolveOS", "copy")
        link("New issue", url(api, "new"), "add", "primary").props('aria-label="New issue"')
        for name, group in NAV.items():
            with box(""):
                label(name, "navlabel")
                for k, (title, icon) in group.items():
                    if allowed(api, k):
                        selected = k == section or section == "timeline" and k == "conversation"
                        ref = (
                            issue
                            if k
                            in {"product", "engineering", "tracking", "conversation", "knowledge"}
                            else ""
                        )
                        anchor = link(
                            title,
                            url(api, k, ref),
                            icon,
                            "navitem" + (" active" if selected else ""),
                        )
                        anchor.props(f'aria-label="{title}"')
                        if selected:
                            anchor.props("aria-current=page")
        with box("railfoot stack tight"):
            if demo:
                badge("Synthetic demo", "accent")
            label("Live inference unavailable" if demo else "Check issue for run status", "small")
            label("Recording & review enabled", "small")
    with box("stage"):
        with box("top", "header"):
            tool("menu", "Toggle navigation", toggle)
            label(api.directory["name"], "dim wide-view")
            ui.icon("chevron_right").classes("muted wide-view")
            label(PAGES[section][0], "crumb grow")
            updated = label("", "muted wide-view")
            link("", url(api, "issues"), "search", "icon wide-view flexline").props(
                'aria-label="Find issues"'
            )
            with (
                ui.link(target=url(api, "notifications"))
                .classes("flexline dim")
                .props('aria-label="Open inbox"')
            ):
                ui.icon("o_notifications", size="22px")
                unread = label("", "count accent")
                unread.set_visibility(False)
            with (
                ui.button(icon="o_contrast", color=None)
                .props('flat aria-label="Change theme"')
                .classes("icon")
            ):
                with ui.menu():
                    for mode in ("light", "dark", "system"):
                        ui.menu_item(
                            mode.title(), lambda m=mode: ui.run_javascript(f"appearance('{m}')")
                        )
            initials = "".join(x[:1] for x in api.profile.full_name.split()[:2]).upper()
            with (
                ui.button(initials, color=None)
                .props('flat aria-label="Account"')
                .classes("portrait icon")
            ):
                with ui.menu().classes("panel"):
                    label(api.profile.full_name, "strong")
                    badge(api.role)
                    if len(api.profile.memberships) > 1:
                        for i, m in enumerate(api.profile.memberships, 1):
                            link(
                                f"Workspace {i} · {human(m.role)}",
                                f"/overview?org={m.organization_id}",
                            )
                    with ui.element("form").props('action="/logout" method="post"'):
                        ui.element("input").props(f"type=hidden name=nonce value={session.csrf}")
                        ui.button("Sign out", color=None).props("type=submit flat").classes(
                            "secondary"
                        )
        main = box("content", "section")
        with main:
            with box("between narrow-view"):
                if demo:
                    badge("Synthetic demo", "accent")
                link("New issue", url(api, "new"), "add", "secondary")
    return main, updated, unread


class Poll:
    def __init__(self, api: API, updated: ui.label, unread: ui.label) -> None:
        self.api = api
        self.updated = updated
        self.unread = unread
        self.job: Callable[[], Awaitable[Any]] | None = None
        self.interval = 18.0
        self.last = 0.0
        self.next = 0.0
        self.errors = 0
        self.client = ui.context.client
        self.refresh_stamp()
        self.timer = ui.timer(2, self.tick, immediate=False)

    def refresh_stamp(self) -> None:
        self.updated.set_text("Updated " + datetime.now().strftime("%H:%M:%S"))

    async def tick(self) -> None:
        if not self.client.has_socket_connection:
            return
        now = asyncio.get_running_loop().time()
        if not self.api.broker.current(self.api.key):
            self.timer.cancel()
            ui.navigate.to("/login?expired=1")
            return
        if now < self.next:
            return
        try:
            if not await ui.run_javascript("return !document.hidden", timeout=2):
                self.next = now + 10
                return
            if now - self.last >= 30:
                data = await self.api.fetch("notifications", limit=1)
                self.unread.set_text(str(data["unread"]))
                self.unread.set_visibility(bool(data["unread"]))
                self.last = now
            if self.job:
                await self.job()
                self.refresh_stamp()
            self.next = now + self.interval
            self.errors = 0
        except (TimeoutError, Problem) as exc:
            if isinstance(exc, Problem) and exc.status in {401, 403, 404}:
                self.timer.cancel()
                ui.navigate.to("/login?expired=1" if exc.status == 401 else "/")
                return
            self.errors += 1
            self.next = now + min(90, 5 * 2 ** min(self.errors, 5))
            self.updated.set_text("Offline · refresh pending")
