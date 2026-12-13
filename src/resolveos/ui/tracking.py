"""Scoped issue ownership, dependency links and requester validation."""

import asyncio
from functools import partial

from nicegui import ui

from .client import API, Data
from .parts import (
    badge,
    box,
    button,
    decision,
    fold,
    glyph,
    head,
    human,
    label,
    link,
    short,
    stamp,
)


def assign(api: API, path: str, action: str, data: Data) -> None:
    people = {
        m["id"]: m["name"] for m in api.directory["members"] if m["role"] in {"ADMIN", "ENGINEER"}
    }
    picker = ui.select(people, label="Accountable team member").props("outlined dense")

    def change() -> None:
        if picker.value not in people:
            ui.notify("Choose an active team member.")
            return
        decision(
            api,
            path,
            human(action),
            f"Assign responsibility to {people[picker.value]}.",
            data | dict(action=action, owner=picker.value),
        )

    button(human(action), change)


def ticket(
    api: API, path: str, t: Data, items: list[Data], responsible: bool, active: bool
) -> None:
    spec = t["work"]
    data = dict(ticket=t["id"], expected=t["version"])
    with box("inset").props("id=t-" + t["id"]):
        with box("between"):
            head(spec["title"], 3)
            badge(t["status"])
        label(f"{t['key']}  ·  {api.name(t['assignee'])}  ·  Revision {t['revision']}", "muted")
        label(spec["scope"])
        for parent in items:
            if parent["id"] in t["requires"]:
                link(
                    "Requires " + parent["work"]["title"] + " · " + human(parent["status"]),
                    "#t-" + parent["id"],
                    "subdirectory_arrow_right",
                )
        fold(
            "Coverage and verification",
            {
                "requirements": spec["coverage"],
                "verification": spec["verification"],
                "objectives": t["objectives"],
                "created": stamp(t["created"]),
            },
        )
        if not active or not t["version"]:
            return
        if responsible and t["reported"] not in {"CANCELLED", "SUPERSEDED", "DONE"}:
            with ui.expansion("Assignment"):
                assign(api, path, "assign", data)
        if t["assignee"] and (responsible or t["assignee"] == str(api.profile.id)):
            moves = {
                "OPEN": ["begin"],
                "READY": ["begin"],
                "IN_PROGRESS": ["progress", "review"],
                "IN_REVIEW": ["begin", "complete"],
            }
            with box("actions"):
                for action in moves.get(t["status"], []):
                    button(
                        human(action),
                        partial(
                            decision,
                            api,
                            path,
                            human(action),
                            f"{spec['title']} · ticket version {t['version']}",
                            data | dict(action=action),
                        ),
                    )


def validation(
    api: API, path: str, i: Data, report: Data, original: str, responsible: bool
) -> None:
    with box("panel"):
        head("Delivery validation")
        label(original, "prose")
        if i["status"] == "CLOSED":
            badge("Closed")
        elif api.staff:
            badge(
                "Eligible for closure" if report["can_close"] else "Closure blocked",
                "good" if report["can_close"] else "warn",
            )
            for reason in report["blocking_reasons"]:
                label(human(reason), "dim")
        if report.get("definition"):
            fold("Expected outcome & acceptance criteria", report["definition"])
            fold("Delivery receipt", report.get("receipt"))
            fold("Verification evidence", report.get("verification"))
        reporter = i["reported_by"] == str(api.profile.id)
        if report.get("feedback"):
            label("Requester response · " + human(report["feedback"]), "strong")
        if (
            i["status"] == "VALIDATING"
            and reporter
            and report.get("request")
            and not report.get("feedback")
        ):
            label("Confirm how the delivered change affected your original problem.", "dim")
            choices = "RESOLVED PARTIALLY_RESOLVED NOT_RESOLVED UNABLE_TO_VALIDATE MORE_INFORMATION".split()
            outcome = ui.select({x: human(x) for x in choices}, label="Your assessment").props(
                "outlined"
            )

            def assess() -> None:
                if outcome.value not in choices:
                    ui.notify("Select a validation outcome.")
                    return
                decision(
                    api,
                    path,
                    "Confirm validation",
                    f"{human(outcome.value)} · Delivery {short(report['binding'])}. The service will recheck closure eligibility.",
                    dict(
                        action="respond",
                        outcome=outcome.value,
                        request=report["request"],
                        binding=report["binding"],
                    ),
                )

            button("Submit validation", assess, "primary")
        if report.get("can_close") and api.role == "ADMIN":
            button(
                "Close issue",
                partial(
                    decision,
                    api,
                    path,
                    "Close issue",
                    "Record verified closure and stop outstanding work.",
                    dict(action="close"),
                ),
                "primary",
            )
        if i["status"] == "CLOSED" and (reporter or responsible):
            button(
                "Reopen issue",
                partial(
                    decision,
                    api,
                    path,
                    "Reopen issue",
                    "Explain what is unresolved. The previous resolution will be disputed and a new cycle started.",
                    dict(action="reopen"),
                ),
            )


async def tracking(api: API, i: Data) -> None:
    root = f"issues/{i['id']}"
    path = root + "/flow"
    state = await api.fetch(path)
    responsible = api.role == "ADMIN" or state.get("owner") == str(api.profile.id)
    active = state["status"] not in {"CLOSED", "CANCELLED", "ESCALATED"}
    with box("panel"):
        with box("between"):
            head("Issue ownership")
            badge(state["status"])
        label(state["update"], "prose")
        if state["enrolled"]:
            label(
                f"Cycle {state['cycle']} · {state['sequence']} events"
                + (" · " + api.name(state["owner"]) if api.staff else ""),
                "muted",
            )
        else:
            label("No active tracking. An administrator can assign an owner.", "muted")
        if api.role == "ADMIN" and active:
            with ui.expansion("Change owner" if state["enrolled"] else "Set up tracking"):
                assign(api, path, "transfer" if state["enrolled"] else "enroll", {})
    if not state["enrolled"]:
        return
    if api.staff or i["reported_by"] == str(api.profile.id):
        report, history = await asyncio.gather(
            api.fetch(path, view="validation"), api.fetch(root + "/messages", limit=1)
        )
        if report["binding"] or i["status"] == "CLOSED":
            validation(api, path, i, report, history["items"][0]["content"], responsible)
    if api.staff:
        tickets, blocks, events = await asyncio.gather(
            *(api.fetch(path, view=k, limit=50) for k in ("tickets", "blockers", "history"))
        )
        items = tickets["tickets"]
        with box("split"):
            with box("panel"):
                head("Engineering tickets")
                if not items:
                    label("No tickets released for the current revision.", "muted")
                for t in items:
                    ticket(api, path, t, items, responsible, active)
            with box("panel"):
                head("Blockers")
                opened = [b for b in blocks["blockers"] if not b["resolved"]]
                if not opened:
                    label("No open blockers in the latest records.", "muted")
                for block in opened:
                    badge(block["category"], "warn")
                    reason = block["reason"]
                    for t in items:
                        reason = reason.replace(t["id"], t["work"]["title"])
                    label(reason)
                    label(
                        api.name(block["responsible"]) + " · " + stamp(block["created_at"]), "muted"
                    )
                    if block["category"] == "MANUAL" and responsible and active:
                        button(
                            "Resolve blocker",
                            partial(
                                decision,
                                api,
                                path,
                                "Resolve blocker",
                                block["reason"],
                                dict(action="unblock", blocker=block["id"]),
                            ),
                        )
                if responsible and active:
                    button(
                        "Record blocker",
                        partial(
                            decision,
                            api,
                            path,
                            "Record blocker",
                            "Work may pause until this condition is resolved.",
                            dict(action="block"),
                        ),
                    )
                if api.role == "ADMIN":
                    follow = await api.fetch(path, view="followups")
                    for job in follow["followups"][:5]:
                        with box("line"):
                            label(human(job.get("reason", "Follow-up")), "strong")
                            label(human(job["state"]) + " · " + stamp(job["due"]), "muted")
        if responsible and active:
            with box("actions"):
                for action in (
                    ["investigate", "propose"]
                    if i["status"] in {"NEW", "REOPENED", "BLOCKED"}
                    else []
                ) + ["escalate"]:
                    button(
                        human(action),
                        partial(
                            decision,
                            api,
                            path,
                            human(action),
                            "Change responsibility or lifecycle for this issue.",
                            dict(action=action),
                        ),
                    )
        with box("panel"):
            head("Lifecycle history")
            for e in events["history"]:
                with box("line flexline"):
                    glyph("history")
                    with box("grow"):
                        label(human(e["kind"]) + " · " + human(e["after"]), "strong")
                        label(e["reason"], "dim")
                        label(stamp(e["created_at"]) + " · " + api.name(e["actor_id"]), "muted")
    else:
        with box("panel"):
            head("Progress")
            for e in state["milestones"]:
                label(stamp(e["at"]) + " · " + e["update"], "line")
