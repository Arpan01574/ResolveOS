"""Search and submission use server-side pagination and current visibility."""

import asyncio

from nicegui import ui

from .client import API, Data, Problem
from .parts import (
    badge,
    box,
    empty,
    glyph,
    head,
    human,
    label,
    link,
    message,
    metric,
    page_buttons,
    short,
    stamp,
    submit,
    title,
    url,
)

STATES = "NEW INVESTIGATING WAITING_FOR_INPUT AWAITING_APPROVAL PROPOSED_RESOLUTION BLOCKED IN_PROGRESS DELIVERED VALIDATING CLOSED REOPENED ESCALATED CANCELLED".split()
CLASSES = "UNKNOWN BUG ENHANCEMENT NEW_FEATURE CONFIGURATION_OR_OPERATIONAL DUPLICATE".split()


def name(row: Data) -> str:
    return str(row["title"] or "Issue " + short(row["id"]))


def next_page(row: Data) -> str:
    return {"PRD": "product", "PATCH": "engineering"}.get(
        row["waiting"],
        "tracking" if row["status"] in {"BLOCKED", "VALIDATING", "DELIVERED"} else "conversation",
    )


def rows(api: API, items: list[Data], section: str = "conversation") -> None:
    if not items:
        empty("No matching issues", "Adjust the filters or create an issue.")
        return
    with box(""):
        for row in items:
            with ui.link(target=url(api, section, row["id"])).classes("line record"):
                with box("stack tight"):
                    label(name(row), "strong")
                    label("#" + short(row["id"]) + "  ·  " + human(row["classification"]), "muted")
                badge(row["status"])
                label(
                    api.name(row["owner"]) if api.staff else human(row["waiting"] or "Recorded"),
                    "dim",
                )
                label(stamp(row["updated_at"]), "muted")


async def overview(api: API) -> None:
    latest, attention, inbox = await asyncio.gather(
        api.fetch("workspace/issues", limit=6),
        api.fetch("workspace/issues", pending=True, limit=4),
        api.fetch("notifications", limit=4),
    )
    with box("between"):
        title(
            "Welcome, " + api.profile.full_name.split()[0],
            f"{api.directory['name']} · {human(api.role)} workspace",
        )
        link("New issue", url(api, "new"), "add", "primary wide-view")
    states = latest["states"]
    with box("stats"):
        metric(
            "Open issues",
            latest["total"] - states.get("CLOSED", 0) - states.get("CANCELLED", 0),
            "inbox",
        )
        metric("Human decisions", latest["pending"], "rate_review", "warn")
        metric("Blocked issues", states.get("BLOCKED", 0), "block", "bad")
        metric("In validation", states.get("VALIDATING", 0), "fact_check", "good")
    with box("split"):
        with box("panel"):
            with box("between"):
                head("Needs attention")
                link("All reviews", url(api, "approvals"))
            with box(""):
                for r in attention["items"]:
                    action = {
                        "PRD": "Review requirements",
                        "PATCH": "Inspect verified candidate",
                        "CLARIFICATION": "Answer clarification",
                    }.get(r["waiting"], "Review request")
                    with ui.link(target=url(api, next_page(r), r["id"])).classes("line flexline"):
                        glyph(
                            "question_answer" if r["waiting"] == "CLARIFICATION" else "assignment",
                            "warn",
                        )
                        with box("grow"):
                            label(name(r), "strong")
                            label(action, "muted")
                        ui.icon("chevron_right", size="21px")
                if not attention["items"]:
                    empty(
                        "No pending questions",
                        "Check ownership for outstanding delivery work.",
                        "done_all",
                    )
        with box("panel"):
            with box("between"):
                head("Recent activity")
                link("Inbox", url(api, "notifications"))
            with box(""):
                for n in inbox["items"]:
                    with ui.link(target=url(api, "tracking", n["issue"])).classes("line flexline"):
                        glyph("notifications_none", "accent" if not n["read"] else "muted")
                        with box("grow"):
                            label(human(n["category"]), "strong")
                            label(stamp(n["created"]), "muted")
                if not inbox["items"]:
                    for item in latest["items"][:4]:
                        with ui.link(target=url(api, "conversation", item["id"])).classes(
                            "line flexline"
                        ):
                            glyph("update", "info")
                            with box("grow"):
                                label(human(item["status"]) + " · #" + short(item["id"]), "strong")
                                label(stamp(item["updated_at"]), "muted")
                    if not latest["items"]:
                        empty("All quiet", "Your updates will appear here.", "notifications_none")
    with box("panel"):
        with box("between"):
            head("Recent issues")
            link("View all", url(api, "issues"))
        rows(api, latest["items"])


async def listing(api: API, section: str) -> None:
    from .shell import PAGES

    title(
        PAGES[section][0],
        "Choose an issue to open its " + human(PAGES[section][0]).lower() + "."
        if section != "issues"
        else "Search reports and follow their progress.",
    )
    with box("panel"):
        with box("filters"):
            search = ui.input("Search titles").props("outlined dense maxlength=200 clearable")

            def select(key: str, options: list[str]) -> ui.select:
                return ui.select({k: human(k) for k in options}, label=key, clearable=True).props(
                    "outlined dense"
                )

            status = select("State", STATES)
            category = select("Class", CLASSES)
            owners = {
                m["id"]: m["name"]
                for m in api.directory["members"]
                if m["role"] in {"ENGINEER", "ADMIN"}
            }
            owner = (
                ui.select(owners, label="Owner", clearable=True).props("outlined dense")
                if api.staff
                else None
            )
            sort = ui.select(
                {"updated": "Updated", "oldest": "Oldest", "title": "Title"},
                value="updated",
                label="Sort",
            ).props("outlined dense")

            async def find() -> None:
                await load(0)

            submit("Apply", find)
            search.on("keydown.enter", find)
        results = box("stack")
        version = 0

        async def load(page: int) -> None:
            nonlocal version
            version += 1
            v = version
            params: Data = dict(
                limit=12,
                offset=page * 12,
                search=search.value or "",
                state=status.value or "",
                classification=category.value or "",
                sort=sort.value,
            )
            if owner and owner.value:
                params["owner"] = owner.value
            try:
                data = await api.fetch("workspace/issues", **params)
            except Problem as exc:
                message(exc)
                return
            if v != version:
                return
            results.clear()
            with results:
                with box("between"):
                    label(
                        f"{data['total']} {'issue' if data['total'] == 1 else 'issues'} · Your access",
                        "muted",
                    )
                    link("Clear filters", url(api, section))
                rows(api, data["items"], "conversation" if section == "issues" else section)
                page_buttons(page, (page + 1) * 12 < data["total"], load)

        await load(0)


def create(api: API) -> None:
    with box("document stack"):
        title("New issue", "Start with the problem or the outcome you want.")
        with box("panel"):
            subject = ui.input("Title (optional)").props("outlined maxlength=200")
            report = ui.textarea(
                "What’s happening?",
                placeholder="Describe the problem you are experiencing or the outcome you want to achieve.",
            ).props("outlined stack-label rows=9 maxlength=10000 counter")
            label(
                "Keep credentials and sensitive customer information out of this report.", "muted"
            )
            label(
                "Submitting saves the report. An assigned owner can start an authorized investigation.",
                "callout",
            )

            async def save() -> None:
                text = report.value.strip()
                if not text:
                    ui.notify("Describe the issue before submitting.", type="warning")
                    return
                record = await api.fetch(
                    "issues",
                    dict(
                        title=subject.value.strip() or text.splitlines()[0][:100],
                        problem_statement=text,
                    ),
                )
                ui.navigate.to(url(api, "conversation", record["id"]))

            with box("actions"):
                submit("Create issue", save, icon="add")
                link("Cancel", url(api, "issues"), css="secondary")


def tabs(api: API, section: str, i: Data) -> None:
    with box("stack"):
        with box("between"):
            with box("kicker"):
                link("Issues", url(api, "issues"))
                label("/  #" + short(i["id"]), "rowid")
            with box("actions"):
                badge(i["status"])
                badge(i["classification"], "accent")
        head(name(i), 1)
        with box("tabs", "nav").props('aria-label="Issue views"'):
            from .shell import PAGES, allowed

            for k in [
                "conversation",
                "timeline",
                "engineering",
                "product",
                "tracking",
                "knowledge",
            ]:
                if allowed(api, k):
                    title_text, icon = PAGES[k]
                    link(
                        "Conversation" if k == "conversation" else title_text,
                        url(api, k, i["id"]),
                        icon,
                        "tab" + (" active" if section == k else ""),
                    )
