"""Versioned business documents, explicitly disclosed reviews and conflict decisions."""

import asyncio
from functools import partial

from nicegui import ui
from starlette.datastructures import QueryParams

from .client import API, Data, Problem
from .issues import name
from .parts import (
    badge,
    box,
    button,
    decision,
    details,
    empty,
    fold,
    head,
    human,
    label,
    link,
    short,
    stamp,
    submit,
    url,
)


def resolve(api: API, path: str, record: Data, pair: Data, position: Data) -> None:
    requirement = record["document"]["sections"]["requirements"][position["requirement"]]
    access = position["value"] if position["attribute"] == "access" else requirement["access"]
    with ui.dialog() as modal, ui.card():
        head("Resolve requirement")
        label(f"Revision {record['number']} · {human(access)}", "muted")
        label(position["statement"], "inset")
        text = ui.textarea("Replacement requirement", value=position["statement"]).props(
            "outlined maxlength=400 rows=3"
        )
        why = ui.input("Decision reason").props("outlined maxlength=120")
        label(
            "The selected statement becomes the source. Check the retained criteria, scope, priority and dependencies before saving.",
            "dim",
        )
        fold(
            "Retained fields",
            {k: v for k, v in requirement.items() if k not in {"statement", "access", "sources"}},
        )

        async def save() -> None:
            if len(text.value.strip()) < 5 or not why.value.strip():
                ui.notify(
                    "Provide a statement of at least five characters and a decision reason.",
                    type="warning",
                )
                return
            body = dict(
                expected=record["number"],
                conflict=pair["id"],
                selected=position["id"],
                reason=why.value.strip(),
                replacement=requirement
                | dict(statement=text.value.strip(), sources=[position["message"]], access=access),
            )
            await api.fetch(path + "/resolve", body)
            ui.navigate.reload()

        with box("actions"):
            button("Cancel", modal.close)
            submit("Create revision", save)
    modal.open()


def conflicts(api: API, path: str, record: Data, pairs: Data, can: bool) -> None:
    for pair in pairs["conflicts"]:
        with box("panel"):
            with box("between"):
                head("Conflicting requirements")
                badge(
                    "Resolved" if pair.get("selected") else "Decision required",
                    "good" if pair.get("selected") else "warn",
                )
            label(pair["reason"], "dim")
            with box("comparison"):
                for p in pair["positions"]:
                    with box("inset"):
                        label(api.name(p["actor"]), "strong")
                        label(p["statement"], "prose")
                        label(
                            f"{human(p['value'])} · {p['population']} · {p['requirement']}", "muted"
                        )
                        if pair.get("selected") == p["id"]:
                            badge("Selected", "good")
                        if can and not pair.get("selected"):
                            button(
                                "Choose this position", partial(resolve, api, path, record, pair, p)
                            )
            if pair.get("selected"):
                label(pair["resolution"] + " · " + api.name(pair["by"]))
            else:
                label(
                    "Approval is blocked until an authorised reviewer resolves the conflict.",
                    "warn",
                )


def reviews(api: API, i: Data, status: Data, approval: Data, can: bool) -> None:
    with box("panel"):
        head("Decision history")
        label("Appointed reviewer · " + api.name(approval["required_reviewer"]), "dim")
        if not approval["reviews"]:
            label("No decision requested for this revision.", "muted")
        for r in approval["reviews"]:
            with box("between"):
                badge(r["status"])
                label(stamp(r["at"]), "muted")
            if r["reason"]:
                label(r["reason"] + " · " + api.name(r["reviewer"]))
            if (
                can
                and r["status"] == "PENDING"
                and status["state"] == "WAITING_FOR_REVIEW"
                and status["digest"] == r["digest"]
            ):
                label(f"Revision {status['number']} · {r['digest']}", "mono")
                label(
                    "Review the proposal, risks and target metrics below before deciding. Approval alone releases no tickets.",
                    "dim",
                )

                def decide(review: Data, choice: str) -> None:
                    path = f"issues/{i['id']}/agent/runs/{review['run']}/interrupts/{review['interrupt']}/respond"
                    decision(
                        api,
                        path,
                        human(choice),
                        f"{name(i)} · revision {status['number']} · {review['digest']}. This decision applies to this exact revision.",
                        dict(choice=choice, binding=review["binding"]),
                    )

                with box("actions"):
                    for choice in ("APPROVE", "REJECT", "REQUEST_CHANGES", "REQUEST_INFORMATION"):
                        button(
                            human(choice),
                            partial(decide, r, choice),
                            "primary" if choice == "APPROVE" else "secondary",
                        )


async def compare(api: API, path: str, record: Data, base: int) -> None:
    number = record["number"]
    previous, delta = await asyncio.gather(
        api.fetch(path, view="document", number=base),
        api.fetch(path, view="compare", number=number, base=base),
    )
    changes = delta["changes"]
    with box("panel"):
        head(f"Changes · v{base} → v{number}")
        label("Each revised document needs a fresh decision.", "warn")
        with box("actions"):
            for k in ("added", "removed", "changed", "opened", "resolved"):
                badge(f"{len(changes[k])} {k}", "accent")
        for field in changes["sections"]:
            head(human(field), 3)
            with box("comparison"):
                for version in [previous, record]:
                    with box("inset"):
                        label(f"Revision {version['number']}", "strong")
                        details(version["document"]["sections"].get(field))
        fold("Decision and acceptance changes", changes)
        fold("Ticket impact", delta["impact"])


async def document(api: API, path: str, record: Data, approved: bool) -> None:
    s = record["document"]["sections"]

    async def source(ref: str) -> None:
        data = await api.fetch(path, view="source", number=record["number"], source=ref)
        with ui.dialog() as modal, ui.card():
            head("Source · " + short(ref))
            details(data)
            button("Close", modal.close)
        modal.open()

    with box("panel"):
        label("Product requirements   /   v" + str(record["number"]), "eyebrow")
        d = s.get("discovery")
        if d:
            head(d["summary"])
            label(d["problem"]["statement"], "prose")
            label(d["workflow"], "dim")
            for k, obj in d["objectives"].items():
                label(f"{human(k)}  ·  {obj['statement']}", "strong accent")
            fold(
                "People, scope & current capabilities",
                {k: d[k] for k in ("users", "stakeholders", "non_goals", "capabilities")},
            )
        solution = s.get("solution")
        if solution:
            head("Proposed approach")
            for key, option in solution["options"].items():
                with box("line stack tight"):
                    if key == solution["selected"]:
                        badge("Selected · " + key, "good")
                    label(option["statement"], "strong")
                    label(option["tradeoff"], "dim")
                    fold("Alternative details", option)
            label(solution["rationale"], "prose")
            fold(
                "Risks, dependencies & constraints",
                {
                    k: v
                    for k, v in solution.items()
                    if k not in {"options", "rationale", "selected"}
                },
            )
        if s["requirements"]:
            head("Requirements")
            for k, r in s["requirements"].items():
                with box("inset"):
                    with box("actions"):
                        label(k, "mono")
                        badge(r["priority"], "accent")
                        label(human(r["kind"]) + " · " + r["objective"], "muted")
                    label(r["statement"], "strong")
                    label(r["rationale"], "dim")
                    fold("Acceptance criteria", r["criteria"])
                    fold(
                        "Dependencies, edge cases & sources",
                        {k: r[k] for k in ("access", "depends", "edge_cases", "sources")},
                    )
        if s["metrics"]:
            head("Success measures")
            for k, m in s["metrics"].items():
                label(human(k) + " · " + m["unit"], "strong")
                with box("comparison"):
                    for text, value in [
                        (human(m["baseline"]) + " baseline", m["value"]),
                        ("Approved target" if approved else "Proposed target", m["target"]),
                    ]:
                        with box("inset"):
                            label(text, "muted")
                            label(value if value is not None else "Unknown", "strong")
                label(m["window"] + " · " + m["population"], "dim")
                label(m["basis"] or "Measurement basis pending")
                fold("Measurement method", m)
                if m["source"] and api.staff:
                    submit("Inspect baseline evidence", partial(source, m["source"]), "secondary")
        fold("Open questions", s["questions"])
        fold("Assumptions", s["assumptions"])
        if api.staff:
            with ui.expansion("Evidence register"):
                for ref, citation in record["document"]["sources"].items():
                    submit(
                        human(citation["kind"]) + " · " + short(ref),
                        partial(source, ref),
                        "secondary",
                    )


async def product(api: API, i: Data, q: QueryParams) -> None:
    iid = i["id"]
    path = f"issues/{iid}/product"
    status = await api.optional(path)
    if not status.get("number"):
        progress = await api.optional(path, view="progress")
        with box("panel"):
            empty(
                "No accessible document",
                "A draft and current disclosure are required for stakeholder review.",
                "description",
            )
            fold("Shared progress", progress.get("progress"))
        return
    head_no = status["number"]
    number = (
        int(q["rev"])
        if q.get("rev", "").isascii() and q.get("rev", "").isdigit() and len(q["rev"]) <= 3
        else head_no
    )
    current = number == head_no
    record, approval, pairs = await asyncio.gather(
        *(
            api.fetch(path, view=view, number=number)
            for view in ("document", "approvals", "conflicts")
        )
    )
    if current and record["digest"] != status["digest"]:
        raise Problem(409)
    can = (
        current
        and str(api.profile.id) == approval["required_reviewer"]
        and api.role in {"ADMIN", "STAKEHOLDER"}
    )
    with box("document stack"):
        with box("between"):
            with box("actions"):
                badge(f"Revision {number}", "accent")
                badge(status["state"] if current else "Historical")
            link("Discuss changes", url(api, "conversation", iid), "forum")
        with ui.expansion("Document identity · " + short(record["digest"])):
            label("Document digest  " + record["digest"], "mono muted")
        if api.staff:
            history = (await api.fetch(path, view="history"))["revisions"]
            with ui.expansion("Revision history", value=number > 1):
                for v in reversed(history):
                    with box("between line"):
                        link(
                            f"v{v['number']} · {v['reason']}",
                            url(api, "product", iid, rev=v["number"]),
                        )
                        label(api.name(v["actor"]) + " · " + stamp(v["at"]), "muted")
                        if v["number"] < number:
                            link(
                                "Compare to v" + str(number),
                                url(api, "product", iid, rev=number, base=v["number"]),
                                "difference",
                            )
        if q.get("base", "").isascii() and q.get("base", "").isdigit() and len(q["base"]) <= 3:
            await compare(api, path, record, int(q["base"]))
            return
        conflicts(api, path, record, pairs, can)
        if current:
            fold("Review blockers", status.get("blockers"))
        if current and status["state"] == "WAITING_FOR_REVIEW":
            reviews(api, i, status, approval, can)
        await document(api, path, record, current and status["state"] == "APPROVED")
        if not current or status["state"] != "WAITING_FOR_REVIEW":
            reviews(api, i, status, approval, False)
        if api.staff:
            await governance(api, path, i, status, number, current)


async def governance(
    api: API, path: str, i: Data, status: Data, number: int, current: bool
) -> None:
    tickets = (await api.fetch(path, view="tickets", number=number))["tickets"]
    with box("panel"):
        head("Engineering handoff")
        if tickets:
            for t in tickets:
                with box("between"):
                    label(t["work"]["title"], "strong")
                    badge(t["status"])
            link("Track current tickets", url(api, "tracking", i["id"]), "account_tree")
        if not current:
            return
        target = dict(number=number, digest=status["digest"])
        if status["state"] == "APPROVED" and api.role == "ADMIN":
            button(
                "Archive approved revision",
                partial(
                    decision,
                    api,
                    path + "/archive",
                    "Archive approved revision",
                    "Retain this approved document as private history. Reuse on another issue requires a separate administrator decision.",
                    target,
                    False,
                ),
            )
        if status["state"] == "APPROVED" and not tickets:
            plans = await api.fetch(path, view="plans")
            for p in plans["plans"]:
                fold("Proposed ticket plan", p["proposal"])
                if not plans["latest_batch"]:
                    button(
                        "Release engineering tickets",
                        partial(
                            decision,
                            api,
                            path + "/tickets",
                            "Release tickets",
                            f"Release plan {p['plan']} for revision {number}.",
                            target | dict(plan=p["plan"]),
                            False,
                        ),
                    )
            if not plans["plans"]:
                label("Waiting for a validated engineering plan.", "muted")
        if status.get("reviewer"):
            button(
                "Disclose to reviewer",
                partial(
                    decision,
                    api,
                    path + "/disclose",
                    "Share document",
                    f"Confirm v{number} is safe to release to the appointed reviewer, including sources and conflicts.",
                    target,
                    False,
                ),
            )
        if api.role == "ADMIN":
            choices = {
                m["id"]: m["name"]
                for m in api.directory["members"]
                if m["role"] in {"ADMIN", "STAKEHOLDER"}
            }
            with ui.expansion("Reviewer appointment"):
                member = ui.select(choices, label="Select reviewer").props("outlined")

                def appoint() -> None:
                    if member.value in choices:
                        decision(
                            api,
                            path + "/authority",
                            "Appoint reviewer",
                            "Changing authority invalidates old approvals. Confirm "
                            + choices[member.value]
                            + ".",
                            dict(reviewer=member.value),
                            False,
                        )

                button("Appoint", appoint)
