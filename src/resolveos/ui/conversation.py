"""Persisted chronology, actionable interrupts and a draft-preserving composer."""

import asyncio
from functools import partial

from nicegui import ui

from .client import API, Data
from .parts import (
    badge,
    box,
    button,
    decision,
    empty,
    fold,
    glyph,
    head,
    human,
    label,
    link,
    quantity,
    stamp,
    submit,
    tool,
    url,
)
from .shell import Poll


async def timeline(api: API, issue: Data) -> None:
    root = f"issues/{issue['id']}"
    run = await api.optional(root + "/agent/runs")
    with box("panel"):
        head("Execution timeline")
        if run.get("id"):
            badge(run["status"])
            fold(
                "Plan & resource consumption",
                {"plan": run["plan"], "usage": run["spend"], "limits": run["limits"]},
            )
            journal = box("stack")

            async def load(cursor: int = 0) -> None:
                batch = (
                    await api.fetch(root + "/agent/runs/" + run["id"] + "/events", after=cursor)
                )["items"]
                with journal:
                    for event in batch:
                        with box("line flexline"):
                            glyph("history")
                            with box("grow stack tight"):
                                label(human(event["kind"]), "strong")
                                label(stamp(event["at"]), "muted")
                                fold("Observed details", event["detail"])
                    if len(batch) == 50:

                        async def more() -> None:
                            await load(batch[-1]["sequence"])
                            next_button.delete()

                        next_button = submit("More events", more, "secondary")

            await load()
        else:
            empty("No personal run", "Open the ownership view for shared progress.", "history")
        if api.staff:
            with ui.expansion("Issue audit · first 100 entries"):
                for e in (await api.fetch(root + "/events", limit=100))["items"]:
                    label(
                        f"{stamp(e['created_at'])} · {human(e['event_type'])} · {api.name(e['actor_user_id'])}"
                    )


def interrupt(api: API, root: str, issue: Data, run: Data) -> None:
    dispatch = run.get("dispatch", {})
    pending = dispatch.get("question") or run.get("pending")
    category = pending["category"] if pending else issue["waiting"]
    if not category:
        return
    with box("callout stack"):
        if category == "CLARIFICATION" and pending:
            with box("flexline"):
                glyph("question_answer")
                head("Your input is needed")
            label(pending["question"], "prose strong")
            answer = ui.textarea("Your answer").props("outlined rows=3 maxlength=400 counter")
            is_partial = ui.checkbox("I only have part of the answer")

            async def reply() -> None:
                if not answer.value.strip():
                    ui.notify("Enter an answer first.", type="warning")
                    return
                await api.fetch(
                    f"{root}/agent/runs/{pending.get('run') or run['id']}/interrupts/{pending['id']}/respond",
                    dict(
                        choice="PARTIAL" if is_partial.value else "ANSWER",
                        response=answer.value.strip(),
                        binding=pending["binding"],
                    ),
                    resume=False,
                )
                ui.navigate.reload()

            submit("Save answer", reply)
            if "shared" in dispatch:
                if dispatch["shared"]:
                    label("Shared with the reporter", "dim")
                else:
                    button(
                        "Share question with reporter",
                        lambda: decision(
                            api,
                            f"{root}/agent/runs/{run['id']}/interrupts/{pending['id']}/share",
                            "Share question",
                            "The reporter will see only this question. Check that it contains no private details. "
                            + pending["question"],
                            dict(binding=pending["binding"]),
                            False,
                        ),
                    )
            label(
                "Authorized workers may continue after an answer."
                if dispatch.get("reason") != "provider_disabled"
                else "Saved answers persist while inference is disabled.",
                "dim",
            )
        elif category in {"PATCH", "PRD"}:
            head("Review requested", 3)
            link(
                "Inspect candidate" if category == "PATCH" else "Read requirements",
                url(api, "engineering" if category == "PATCH" else "product", issue["id"]),
                "arrow_forward",
            )
        elif pending and api.staff:
            label(pending["question"], "strong")
            label("Binding  " + pending["binding"], "mono")

            def review(choice: str) -> None:
                decision(
                    api,
                    f"{root}/agent/runs/{run['id']}/interrupts/{pending['id']}/respond",
                    human(choice),
                    pending["question"],
                    dict(choice=choice, binding=pending["binding"]),
                )

            with box("actions"):
                for choice in ("APPROVE", "DENY"):
                    button(human(choice), partial(review, choice))


async def conversation(api: API, issue: Data, poll: Poll, demo: bool) -> None:
    rid = issue["id"]
    root = f"issues/{rid}"
    offset = max(0, issue["version"] - 50)

    async def snapshot() -> tuple[Data, Data, Data]:
        history, run, flow, dispatch = await asyncio.gather(
            api.fetch(root + "/messages", limit=50, offset=offset),
            api.optional(root + "/agent/runs"),
            api.fetch(root + "/flow"),
            api.fetch(root + "/agent/runs/dispatch"),
        )
        return history, run | {"dispatch": dispatch}, flow

    history, run, flow = await snapshot()

    def jump() -> None:
        ui.run_javascript(
            "const feed=document.querySelector('.feed'); feed.scrollTop=feed.scrollHeight"
        )
        changed.set_visibility(False)

    with box("work") as layout:
        with box("panel"):
            with box("between"):
                with box("flexline"):
                    glyph("auto_awesome")
                    head("Issue conversation")
                with box("actions"):
                    tool("south", "Jump to latest", jump)

                    def toggle() -> None:
                        side.set_visibility(not side.visible)
                        layout.classes(toggle="closed")

                    tool("view_sidebar", "Toggle inspector", toggle)
            earlier = box("")
            feed = box("feed").props('tabindex=0 role=log aria-label="Conversation"')
            changed = button("Jump to new messages", jump)
            changed.set_visibility(False)
            action = box("")
            composer = ui.textarea(
                "Add a message", placeholder="Share context or ask a question…"
            ).props("outlined stack-label rows=2 maxlength=10000")

            async def send() -> None:
                value = composer.value
                if not value.strip():
                    ui.notify("Write a message first.", type="warning")
                    return
                await api.fetch(root + "/messages", dict(content=value))
                if composer.value == value:
                    composer.set_value("")
                await refresh(True)

            with box("between"):
                label("Enter to send · Shift + Enter for a new line", "muted")
                submit("Send", send, icon="send").classes("send-message")
            composer.on(
                "keydown",
                js_handler="""event => {
                if(event.key==='Enter' && !event.shiftKey && !event.isComposing){
                    event.preventDefault(); document.querySelector('.send-message')?.click()
                }}""",
            )
        side = box("stack", "aside")

    def draw() -> None:
        feed.clear()
        with feed:
            for m in history["items"]:
                actor = m["actor_user_id"]
                mine = actor == str(api.profile.id)
                with box("stack tight note" if mine else "stack tight"):
                    with box("kicker"):
                        label("You" if mine else api.name(actor), "strong")
                        label(stamp(m["created_at"]))
                    label(m["content"], "prose")
            with box("stack tight"):
                with box("kicker"):
                    glyph("auto_awesome")
                    label("ResolveCore", "strong accent")
                    label(
                        "Recorded fixture"
                        if run.get("provider_profile") == "fixture"
                        else run.get("provider_profile") or "Status"
                    )
                if run.get("classification"):
                    classification = run["classification"]
                    badge(classification.get("label", "Proposed"))
                    if classification.get("disposition"):
                        label(human(classification["disposition"]), "prose strong")
                    if classification.get("certainty"):
                        label(
                            human(classification["certainty"])
                            + " · "
                            + ("Committed" if classification.get("committed") else "Proposed"),
                            "muted",
                        )
                    if classification.get("reason"):
                        label(classification["reason"], "prose")
                    fold("Policy comparison", classification.get("comparison"))
                    if classification.get("next_step"):
                        label(classification["next_step"], "dim")
                    fold("Supporting evidence", classification.get("evidence"))
                if run.get("conclusion"):
                    fold("Run outcome", run["conclusion"])
                label(flow["update"], "dim")
                if (
                    run.get("status") == "RUNNING"
                    and run["dispatch"].get("reason") == "provider_disabled"
                ):
                    label(
                        "Run state recorded as running. No model is executing in this offline session.",
                        "warn",
                    )
        side.clear()
        with side, box("panel"):
            head("Investigation")
            badge(run.get("status", "No personal run"), "" if run.get("status") else "muted")
            if api.staff:
                label("Owner · " + api.name(flow.get("owner")), "dim")
            d = run["dispatch"]
            if d.get("binding") and api.staff and not demo:
                title = "Start " + d["stage"]
                button(
                    title,
                    lambda: decision(
                        api,
                        root + "/agent/runs/dispatch",
                        title,
                        (
                            f"{d['purpose']}. Free campaign {d['campaign']} has {d['requests_left']} of {d['request_limit']} requests "
                            f"and {d['reservation_left']} of {d['reservation_limit']} reservation units remaining. "
                            f"Confirmation {d['binding'][:12]}. No publication, approval or deployment is included."
                        ),
                        {"binding": d["binding"]},
                        False,
                    ),
                )
            elif d["reason"] == "active_run":
                label("Investigation in progress", "strong")
            elif d["reason"] == "review_outcome":
                label("Review the recorded outcome before proceeding.", "dim")
            else:
                label(
                    "Live inference unavailable"
                    if d["reason"] == "provider_disabled" or demo
                    else "Dispatch unavailable · " + str(d["reason"]).replace("_", " "),
                    "warn strong",
                )
                label(
                    "Messages are saved. Model replies are paused."
                    if d["reason"] == "provider_disabled"
                    else human(d["reason"] or "demo"),
                    "muted",
                )
            if run.get("progress"):
                p = run["progress"]
                calls = quantity(p.get("calls", p["last_step"]), "model call")
                if "completed_steps" in p:
                    saved = quantity(p["completed_steps"], "saved step")
                    uses = quantity(p["successful_tools"], "successful tool use")
                    label(f"{saved} · {uses} · {calls}", "strong")
                    if p.get("reused_proposals"):
                        label(quantity(p["reused_proposals"], "reused model proposal"), "dim")
                    if last := p.get("last_success"):
                        label(
                            f"Step {last['step']} saved · {human(last['tool'] or last['kind'])}",
                            "dim",
                        )
                    if p.get("failed_steps"):
                        label(quantity(p["failed_steps"], "unsuccessful step"), "muted")
                    if wait := p.get("waiting"):
                        label(
                            f"Step {wait['step']} paused · {human(wait['reason'])}", "warn strong"
                        )
                        if check := wait.get("next_check"):
                            label(f"Next capacity check · {stamp(check)}", "dim")
                        elif wait.get("state") == "RUNNING":
                            label("Checking capacity", "dim")
                        else:
                            label("No automatic retry scheduled", "dim")
                else:
                    label(f"{calls} · {quantity(p['tools'], 'tool use')}", "strong")
                fold("Current plan", run.get("plan"))
                link("Execution timeline", url(api, "timeline", rid), "history")
            if issue["repair"]:
                link("Review engineering", url(api, "engineering", rid), "code")
            link("Explore evidence", url(api, "knowledge", rid), "local_library")
            link("Track ownership", url(api, "tracking", rid), "account_tree")
            if "cancel" in run.get("available", []):
                button(
                    "Cancel run",
                    lambda: decision(
                        api,
                        root + "/agent/runs/" + run["id"] + "/cancel",
                        "Cancel run",
                        "Stop the current investigation and retire pending actions.",
                        {},
                        False,
                    ),
                )
        poll.interval = 2 if run.get("status") in {"CREATED", "RUNNING"} and not demo else 16

    refreshing = asyncio.Lock()

    async def refresh(force: bool = False) -> None:
        async with refreshing:
            await reconcile(force)

    async def reconcile(force: bool) -> None:
        nonlocal history, run, flow, offset
        new = await api.fetch(root)
        if new["version"] > offset + 50:
            offset = new["version"] - 50
        old_prompt = (run.get("pending"), run["dispatch"])
        saved = (history, run, flow)
        history, run, flow = await snapshot()
        if force or saved != (history, run, flow):
            near = force or await ui.run_javascript(
                "const f=document.querySelector('.feed'); return f.scrollHeight-f.scrollTop-f.clientHeight < 65"
            )
            previous_top = (
                0
                if near
                else await ui.run_javascript("return document.querySelector('.feed').scrollTop")
            )
            draw()
            if old_prompt != (run.get("pending"), run["dispatch"]):
                action.clear()
                with action:
                    interrupt(api, root, issue | {"waiting": None}, run)
            if near:
                jump()
            else:
                if isinstance(previous_top, (int, float)) and 0 <= previous_top < 100000000:
                    ui.run_javascript(
                        f"document.querySelector('.feed').scrollTop={int(previous_top)}"
                    )
                changed.set_visibility(True)

    if offset:

        async def previous() -> None:
            records = await api.fetch(
                root + "/messages", limit=min(offset, 50), offset=max(0, offset - 50)
            )
            with ui.dialog() as modal, ui.card():
                head("Earlier messages")
                for m in records["items"]:
                    label(api.name(m["actor_user_id"]), "strong")
                    label(m["content"], "prose")
                button("Close", modal.close)
            modal.open()

        with earlier:
            submit("Previous messages", previous, "secondary")
    draw()
    with action:
        interrupt(api, root, issue, run)
    poll.job = refresh
