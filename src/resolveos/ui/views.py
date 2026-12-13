"""Shared decisions, private notifications, recall and operational projections."""

import asyncio
from datetime import UTC, datetime
from functools import partial

from nicegui import ui
from starlette.datastructures import QueryParams

from .client import API, Data, Problem
from .engineering import engineering
from .issues import name, next_page
from .parts import (
    badge,
    box,
    button,
    details,
    empty,
    fold,
    glyph,
    head,
    human,
    label,
    link,
    metric,
    page_buttons,
    quantity,
    short,
    stamp,
    submit,
    title,
    url,
)
from .product import product
from .tracking import tracking


async def approvals(api: API, page: int) -> None:
    title(
        "Approvals",
        "Review the underlying evidence before deciding. Groups reflect this page of visible issues.",
    )
    batch = await api.fetch("workspace/issues", limit=8, offset=page * 8)
    groups: dict[str, list[tuple[Data, str, str, str]]] = {
        k: [] for k in ("Your attention", "Waiting for others", "Completed", "Declined or stale")
    }
    actor = str(api.profile.id)

    async def inspect(i: Data) -> None:
        page = next_page(i)
        waiting = i["waiting"]
        mine = "Your attention"
        others = "Waiting for others"

        def add(group: str, action: str, view: str, why: str) -> None:
            groups[group].append((i, action, view, why))

        if waiting and waiting != "PRD":
            add(
                mine,
                {"CLARIFICATION": "Answer question", "PATCH": "Inspect candidate"}.get(
                    waiting, "Review request"
                ),
                page,
                "Current " + human(waiting).lower() + " request",
            )
        if i["status"] in {"VALIDATING", "DELIVERED"}:
            add(
                mine if actor == i["reported_by"] else others,
                "Delivery validation",
                "tracking",
                "Review the delivery and current closure gate.",
            )
        if api.role == "REQUESTER":
            return
        p = await api.optional(f"issues/{i['id']}/product")
        if not p.get("number"):
            return
        state = p["state"]
        desc = f"Revision {p['number']} · {human(state)} · {api.name(p['reviewer'])}"
        if state == "WAITING_FOR_REVIEW" or p["conflicts"]:
            add(
                mine if actor == p["reviewer"] else others,
                "Resolve conflict" if p["conflicts"] else "Requirements review",
                "product",
                desc,
            )
        elif state == "APPROVED":
            add("Completed", "Requirements approved", "product", desc)
            if api.staff:
                plans = await api.fetch(f"issues/{i['id']}/product", view="plans")
                if not plans["latest_batch"] and plans["plans"]:
                    add(mine, "Confirm ticket release", "product", desc)
        elif state in {"REJECT", "REQUEST_CHANGES", "REQUEST_INFORMATION", "STALE"}:
            add("Declined or stale", "Inspect decision", "product", desc)

    for start in range(0, len(batch["items"]), 3):
        await asyncio.gather(*(inspect(i) for i in batch["items"][start : start + 3]))
    for group, entries in groups.items():
        if not entries:
            continue
        with box("panel"):
            with box("between"):
                head(group)
                label(len(entries), "count accent")
            for row, action, view, reason in entries:
                with ui.link(target=url(api, view, row["id"])).classes("line flexline"):
                    glyph(
                        "task_alt" if group == "Completed" else "assignment",
                        "good" if group == "Completed" else "accent",
                    )
                    with box("grow"):
                        label(name(row), "strong")
                        label(reason, "muted")
                    label(action, "strong accent")
                    ui.icon("chevron_right")
    if not any(groups.values()):
        empty("No decisions on this page", "Pending reviews appear here when available.")
    page_buttons(
        page,
        batch["total"] > (page + 1) * 8,
        lambda v: ui.navigate.to(url(api, "approvals", page=v)),
    )


async def notifications(api: API, page: int) -> None:
    data = await api.fetch("notifications", limit=15, offset=page * 15)
    title("Notifications", f"{data['unread']} unread · Private to your account")

    async def mark(n: Data) -> None:
        await api.fetch(f"notifications/{n['id']}/read", {})
        ui.navigate.reload()

    with box("panel"):
        if not data["items"]:
            empty("Your inbox is clear", "Updates on assigned work and requests will appear here.")
        for n in data["items"]:
            with box("line between"):
                with box("flexline grow"):
                    glyph(
                        "drafts" if n["read"] else "mark_email_unread",
                        "muted" if n["read"] else "accent",
                    )
                    with box("stack tight grow"):
                        label(human(n["category"]), "strong")
                        label(n["message"], "dim")
                        label(
                            stamp(n["created"]) + " · " + ("Read" if n["read"] else "Unread"),
                            "muted",
                        )
                        target = (
                            "conversation"
                            if n["category"]
                            in {"CLARIFICATION", "PENDING_APPROVAL", "WAITING_FOR_INPUT"}
                            else "tracking"
                        )
                        link("Open issue #" + short(n["issue"]), url(api, target, n["issue"]))
                if not n["read"]:
                    submit("Mark read", partial(mark, n), "secondary")
    page_buttons(
        page, len(data["items"]) == 15, lambda v: ui.navigate.to(url(api, "notifications", page=v))
    )


async def knowledge(api: API, i: Data) -> None:
    with box("panel"):
        head("Knowledge & evidence")
        label(
            "Search visible conversation and archive sources. Verify claims against current policy.",
            "muted",
        )
        with box("actions"):
            field = (
                ui.input("Find a policy, phrase or record", value="")
                .props("outlined maxlength=500 clearable")
                .classes("grow")
            )
            modes = {"hybrid": "Automatic", "lexical": "Keywords", "recent": "Recent"}
            if api.staff:
                modes.update(semantic="Semantic", exact="Exact reference")
            mode = (
                ui.select(modes, value="hybrid", label="Method")
                .props("outlined")
                .style("width:150px")
            )
        history = ui.checkbox("Include historical material") if api.staff else None

        async def search() -> None:
            query = (field.value or "").strip()
            selected = mode.value if query else "recent"
            data = await api.fetch(
                f"issues/{i['id']}/knowledge",
                dict(query=query, mode=selected, limit=15, history=bool(history and history.value)),
            )
            results.clear()
            with results:
                with box("between"):
                    count = quantity(len(data["hits"]), "result")
                    label(f"{count} · {human(selected)}", "strong")
                    badge(data["quality"])
                label("Semantic coverage · " + human(data["semantic"]), "muted")
                if not data["hits"]:
                    empty("No matching sources", "Try a shorter phrase or keywords.")
                for h in data["hits"]:
                    with box("line stack tight"):
                        with box("actions"):
                            badge(h["source"], "accent")
                            badge(h["state"])
                            if h.get("active") is False:
                                badge("Historical", "warn")
                        head(h["heading"] or human(h["category"]), 3)
                        label(h["body"] + ("…" if h["truncated"] else ""), "prose")
                        label(
                            stamp(h["occurred"])
                            + " · "
                            + ("Issue" if h["issue_id"] else "Organisation")
                            + " · "
                            + ("Version " + str(h["version"]) if h["version"] else "Unversioned"),
                            "muted",
                        )
                        fold(
                            "Source and applicability",
                            {
                                k: h[k]
                                for k in (
                                    "reference",
                                    "category",
                                    "starts",
                                    "ends",
                                    "state",
                                    "active",
                                    "id",
                                )
                            },
                        )

        with box("actions"):
            submit("Search", search, icon="search")
            label("Blank search shows recent records", "muted")
        results = box("stack")
        await search()


async def operations(api: API) -> None:
    title(
        "Operations",
        "Current organisation snapshot · Optional integrations are reported separately.",
    )

    async def health(name: str) -> str:
        try:
            return str((await api.fetch("/health/" + name))["status"])
        except Problem:
            return "Unavailable"

    live, ready = await asyncio.gather(health("live"), health("ready"))
    with box("actions"):
        badge("API · " + live, tone="good" if live == "live" else "bad")
        badge("Database · " + ready, tone="good" if ready == "ready" else "bad")
        button("Refresh", ui.navigate.reload)
    data = await api.fetch("operations")
    jobs = data["counts"]["flow_jobs"]
    with box("stats"):
        for k, ic in (
            ("PENDING", "schedule"),
            ("RUNNING", "bolt"),
            ("SUCCEEDED", "done_all"),
            ("DEAD_LETTER", "report_problem"),
        ):
            metric(human(k), jobs.get(k, 0), ic)
    with box("grid"):
        with box("panel"):
            head("Application generation")
            details(data.get("generation", {}))
            head("Workers")
            for w in data["workers"]:
                with box("between line"):
                    age = max(
                        0,
                        int(
                            (datetime.now(UTC) - datetime.fromisoformat(w["beat"])).total_seconds()
                        ),
                    )
                    label(f"{w['profile']} · {age}s since heartbeat", "dim")
                    badge(w["health"])
            if not data["workers"]:
                label("No worker heartbeat recorded.", "muted")
            head("Job queue")
            details(data["queue"])
        with box("panel"):
            head("Integrations")
            for k, v in data["integrations"].items():
                with box("line between"):
                    label(k.upper() if k == "crm" else human(k), "strong")
                    badge(v)
            label("A native probe is required to confirm Docker and CRM availability.", "muted")
    fold("Current process requests", data["http_process"])
    fold("Organisation counts", data["counts"])


async def evaluations(api: API) -> None:
    from .results import REPORTS

    title("ResolveBench", "Provider readiness and reviewed measurements")
    if api.role == "ADMIN":
        with box("panel stack tight"):
            with box("between"):
                head("Current provider readiness")
                button("Refresh", ui.navigate.reload)
            try:
                info = (await api.fetch("operations"))["integrations"]
            except Problem:
                label("Current status unavailable. Try refreshing.", "muted")
            else:
                details = info.get("readiness", {})
                label("Application provider · " + human(info["provider"]), "strong")
                if details:
                    label(
                        "Credential at last check · "
                        + human(details["credential"])
                        + " · Groq organization "
                        + human(details["account_scope"]),
                        "dim",
                    )
                    gate = {
                        "campaign_allocation": "Insufficient campaign allocation",
                        "campaign_exhausted": "Campaign exhausted",
                        "daily_exhausted": "Daily model capacity exhausted",
                        "provider_limit": "Provider limit",
                        "capacity_available": "Local capacity available",
                    }.get(details["engineering"], human(details["engineering"]))
                    label("New repair preflight · " + gate, "strong")
                    if details.get("guard_backend") == "local":
                        label(
                            f"Local Prompt Guard · {details['screen_limit']} windows per run · excluded from Groq balances",
                            "muted",
                        )
                    if campaign := details.get("campaign_id"):
                        label("Campaign · " + campaign, "dim")
                    if "requests" in details:
                        label(
                            f"{details['requests']} provider requests · {details['reserved_units']:,} reserved units",
                            "dim",
                        )
                        label(
                            f"{details['requests_left']} calls and {details['reserved_units_left']:,} units remain in the campaign.",
                            "muted",
                        )
                    if "recovery_left" in details:
                        label(
                            f"Linked recovery · {details['recovery_left']} requests still authorized",
                            "strong",
                        )
                    if check := details.get("review_check"):
                        label("Independent evidence controls · " + human(check), "dim")
                    if when := details.get("eligible_utc"):
                        label(f"Estimated local capacity recovery · {when} UTC", "muted")
                    if last := details.get("last_model_response"):
                        label("Latest model request · " + human(last), "dim")
                    for model, balance in details.get("remaining", {}).items():
                        label(f"{model} · {balance['units']:,} daily units left locally", "muted")
                label(
                    "Refresh reads the local ledger. Provider limits and billing may differ.",
                    "muted",
                )
    with box("callout stack tight"):
        head("Historical evaluations")
        label(
            "Recorded outcomes below are snapshots. Suites overlap. A tool result alone does not verify a repair."
        )
    with box("grid"):
        for record in REPORTS:
            with box("panel"):
                with box("between"):
                    head(record.name)
                    badge(record.kind, "warn" if record.kind == "Blocked" else "accent")
                label(record.measure, "number")
                label(record.context, "dim")
                label(f"{record.revision} · {record.source}", "muted")
    label(
        "Sources · docs/FINAL_EVALUATION.md and the dated suite reports in docs/results/.",
        "muted",
    )


async def show(section: str, api: API, item: Data, q: QueryParams) -> None:
    cursor = q.get("page", "0")
    page = int(cursor) if cursor.isascii() and cursor.isdigit() and len(cursor) <= 4 else 0
    match section:
        case "approvals":
            await approvals(api, page)
        case "engineering":
            await engineering(api, item, q.get("attempt", ""))
        case "product":
            await product(api, item, q)
        case "tracking":
            await tracking(api, item)
        case "knowledge":
            await knowledge(api, item)
        case "notifications":
            await notifications(api, page)
        case "operations":
            await operations(api)
        case "evaluations":
            await evaluations(api)
        case _:
            raise Problem(404)
