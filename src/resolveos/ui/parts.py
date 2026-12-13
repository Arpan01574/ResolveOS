"""Safe text, links, forms and feedback shared by all workspaces."""

import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from nicegui import ui
from nicegui.element import Element

from .client import API, Data, Problem

type Action = Callable[[], Awaitable[None]]


def box(css: str = "stack", tag: str = "div") -> Element:
    return ui.element(tag).classes(css)


def label(value: object, css: str = "") -> ui.label:
    return ui.label(str(value)).classes(css)


def head(value: str, level: int = 2) -> None:
    with box("", f"h{level}"):
        label(value)


def human(s: object) -> str:
    t = str(s).replace("_", " ")
    return t.capitalize() if t.isupper() or t.islower() else t


def quantity(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def short(ref: object) -> str:
    return str(ref)[:8]


def stamp(iso: str | None) -> str:
    if not iso:
        return "No date"
    return datetime.fromisoformat(iso).astimezone().strftime("%d %b · %H:%M")


def glyph(icon: str, tone: str = "accent") -> None:
    with box("glyph " + tone):
        ui.icon("o_" + icon)


def tint(value: str) -> str:
    k = value.upper()
    if k in {"INFRASTRUCTURE_ERROR", "TIMED_OUT", "UNKNOWN_OUTCOME"}:
        return "bad"
    if k in {
        "APPROVED",
        "PASSED",
        "READY",
        "SUCCEEDED",
        "READ",
        "CLOSED",
        "COMPLETED",
        "LIVE",
        "AVAILABLE",
        "RESOLVED",
        "DELIVERED",
        "CONFIRMED",
    }:
        return "good"
    if k in {
        "FAILED",
        "ESCALATED",
        "DENIED",
        "REJECT",
        "DEAD_LETTER",
        "CANCELLED",
        "STALE",
        "BLOCKED",
        "DISPUTED",
    }:
        return "bad"
    if any(
        w in k
        for w in (
            "PENDING",
            "WAIT",
            "REVIEW",
            "WARN",
            "DISABLED",
            "UNKNOWN",
            "UNVERIFIED",
            "UNAVAILABLE",
            "EXHAUST",
        )
    ):
        return "warn"
    return "info"


def badge(value: object, tone: str = "") -> None:
    label(human(value), "badge " + (tone or tint(str(value))))


def url(api: API, section: str, iid: str = "", **params: Any) -> str:
    return (
        "/"
        + section
        + ("/" + iid if iid else "")
        + "?"
        + urlencode({"org": str(api.org), **params})
    )


def link(title: str, target: str, icon: str = "", css: str = "flexline") -> ui.link:
    with ui.link(target=target).classes(css) as a:
        if icon:
            ui.icon("o_" + icon, size="20px")
        label(title, "copy")
    return a


def button(
    title: str, fn: Callable[[], Any], style: str = "secondary", icon: str = ""
) -> ui.button:
    return (
        ui.button(title, on_click=fn, color=None, icon="o_" + icon if icon else None)
        .props("flat no-caps")
        .classes(style)
    )


def tool(icon: str, title: str, fn: Callable[[], Any]) -> ui.button:
    return button("", fn, "icon", icon).props(f'aria-label="{title}"').tooltip(title)


def title(name: str, description: str) -> None:
    with box("stack tight"):
        head(name, 1)
        label(description, "dim")


def empty(name: str, hint: str, icon: str = "inbox") -> None:
    with box("stack tight empty"):
        glyph(icon)
        head(name, 3)
        label(hint, "muted")


def details(value: Any, depth: int = 0) -> None:
    """Display typed facts only. Never interpret record content as markup or URLs."""
    if value is None or value == "" or value == [] or value == {}:
        label("None recorded", "muted")
    elif isinstance(value, dict):
        for key, v in value.items():
            if v is None or v == [] or v == {}:
                continue
            with box("facts"):
                label(human(key), "muted")
                with box("stack tight"):
                    details(v, depth + 1)
    elif isinstance(value, list):
        if all(isinstance(x, str) for x in value):
            for x in value:
                label("• " + display(x), "dim")
        else:
            for x in value:
                with box("inset"):
                    details(x, depth + 1)
    else:
        label(display(str(value)), "prose")


def display(value: str) -> str:
    if re.fullmatch(r"[a-f0-9]{8}-[a-f0-9-]{27}", value):
        return "#" + short(value)
    return value


def fold(name: str, value: Any) -> None:
    if value:
        with ui.expansion(name):
            details(value)


def message(exc: Problem) -> None:
    if exc.status == 401:
        ui.navigate.to("/login?expired=1")
    else:
        ui.notify(exc.message, type="negative", timeout=7500)


def submit(text: str, task: Action, style: str = "primary", icon: str = "") -> ui.button:
    busy = False

    async def run() -> None:
        nonlocal busy
        if busy:
            return
        busy = True
        b.disable()
        b.props("loading")
        try:
            await task()
        except Problem as exc:
            message(exc)
        finally:
            if not b.is_deleted:
                b.props(remove="loading")
                b.enable()
            busy = False

    b = button(text, run, style, icon)
    return b


def dialog(
    title_text: str,
    explain: str,
    action: str,
    task: Callable[[str], Awaitable[None]],
    reason: bool = True,
) -> None:
    with ui.dialog() as d, ui.card():
        head(title_text)
        label(explain, "dim")
        field = (
            ui.textarea("Decision reason").props("outlined maxlength=360 rows=3")
            if reason
            else None
        )

        async def save() -> None:
            value = field.value.strip() if field else ""
            if field and not value:
                ui.notify("Include a reason to continue.", type="warning")
                return
            await task(value)
            d.close()

        with box("actions"):
            button("Cancel", d.close)
            submit(action, save)
    d.open()


def decision(
    api: API, path: str, action: str, context: str, payload: Data, reason: bool = True
) -> None:
    async def apply(text: str) -> None:
        body = payload.copy()
        if reason:
            body["response" if "/interrupts/" in path else "reason"] = text
        result = await api.fetch(
            path, body, **({"resume": False} if "/interrupts/" in path else {})
        )
        if result.get("conclusion", {}).get("reason") == "stale_review":
            raise Problem(409, code="stale_review")
        ui.navigate.reload()

    dialog(action, context, action, apply, reason)


def metric(name: str, value: object, icon: str, tone: str = "accent") -> None:
    with box("panel"):
        with box("between"):
            label(name, "dim strong")
            glyph(icon, tone)
        label(value, "number")


def page_buttons(page: int, more: bool, move: Callable[[int], Any]) -> None:
    if page or more:
        with box("between"):
            if page:
                button("Previous", lambda: move(page - 1))
            label(f"Page {page + 1}", "muted")
            if more:
                button("Next", lambda: move(page + 1))
