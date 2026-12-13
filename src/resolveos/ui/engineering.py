"""Read-only source, controller receipts and exact, human-bound review."""

import re
from functools import partial

from nicegui import ui

from .client import API, Data
from .parts import (
    badge,
    box,
    button,
    decision,
    details,
    empty,
    fold,
    glyph,
    head,
    human,
    label,
    link,
    short,
    url,
)


def lines(diff: str) -> list[tuple[str, str]]:
    old = new = 0
    result = []
    for row in diff.splitlines():
        match = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", row)
        if match:
            old, new = map(int, match.groups())
            result.append(("info", row))
        elif not old and not new or row.startswith("\\"):
            result.append(("muted", row))
        else:
            plus, minus = row.startswith("+"), row.startswith("-")
            before, after = "" if plus else str(old), "" if minus else str(new)
            result.append(
                ("add" if plus else "remove" if minus else "", f"{before:>5} {after:>5}   {row}")
            )
            old += int(not plus)
            new += int(not minus)
    return result


def diff_view(diff: str) -> None:
    with box("between"):
        head("Unified diff")

        def copy() -> None:
            ui.run_javascript(
                "navigator.clipboard.writeText(document.querySelector('.source-copy').textContent)"
            )

        button("Copy diff", copy, icon="content_copy")
    label(diff, "source-copy").style("display:none")
    for block in re.split(r"(?m)(?=^--- a/)", diff):
        if not block:
            continue
        title = block.splitlines()[0].removeprefix("--- a/")
        with ui.expansion(title, value=True):
            with box("code").props(
                'tabindex=0 aria-label="Unified diff with old and new line numbers"'
            ):
                for tone, line in lines(block):
                    with box(tone, "pre"):
                        label(line)


def receipt(r: Data) -> None:
    a = r["assessment"]
    controller = r.get("controller") or {}
    with box("stack tight"):
        with box("between"):
            head("Protected verification")
            badge(a["outcome"])
        label(
            f"{human(r['job']['profile'])} · {controller.get('duration_ms', 'Unknown')} ms · {r['dataset']}",
            "muted",
        )
        if a.get("protected_passed") is not None:
            with box("actions"):
                badge(f"{a['protected_passed']} passed", "good")
                badge(
                    f"{a['protected_failed']} failed", "bad" if a["protected_failed"] else "muted"
                )
            for k, title in (
                ("remaining", "Still failing"),
                ("regressions", "Regressed"),
                ("fail_to_pass", "Recovered"),
                ("pass_to_pass", "Preserved"),
            ):
                if a[k]:
                    with box("flexline"):
                        glyph(
                            "check" if k in ("pass_to_pass", "fail_to_pass") else "close",
                            "good" if k in ("pass_to_pass", "fail_to_pass") else "bad",
                        )
                        with box("grow"):
                            label(title, "strong")
                            label(" · ".join(human(x) for x in a[k]), "dim")
        else:
            label("No protected check count was reported.", "warn")
        fold(
            "Execution provenance",
            {
                "operation": r["job"]["operation"],
                "workspace": r["job"]["workspace"],
                "artifacts": r.get("artifacts"),
                **{
                    k: controller.get(k)
                    for k in (
                        "started_at",
                        "finished_at",
                        "cleanup",
                        "images",
                        "status",
                        "error",
                        "execution_id",
                    )
                },
            },
        )


def review(api: API, i: Data, packet: Data, attempt: Data) -> None:
    pub = packet.get("publication")
    if not pub:
        empty("No publication packet", "A review requires verified candidate evidence.")
        return
    review = pub["review"]
    material = review["material"]
    with box("panel"):
        with box("between"):
            head("Review & publication")
            badge(pub["status"])
        label(material["preview"]["title"], "strong")
        for line in material["preview"]["body"].splitlines():
            if line.startswith("## "):
                head(line[3:], 3)
            elif line.startswith("ResolveOS issue "):
                label("Issue #" + short(i["id"]) + " · Attempt " + str(attempt["number"]), "muted")
            else:
                label(line, "prose")
        label("Candidate  " + attempt["candidate"], "mono")
        if packet["provider_profile"] == "fixture":
            label("Scripted review contract · Independent live review outstanding", "warn")
        fold("Reviewer assessment", review["independent"])
        fold("Intended destination", material["destination"])
        fold("Publication outcome", pub.get("outcome"))
        label(
            "Publication is unavailable here. This review cannot merge, deploy or close the issue.",
            "muted",
        )
        pending = packet.get("pending")
        if pending and i["waiting"] == "PATCH" and attempt["verified"]:

            def decide(choice: str, name: str) -> None:
                decision(
                    api,
                    f"issues/{i['id']}/agent/runs/{packet['run']}/interrupts/{pending['id']}/respond",
                    name,
                    f"{pending['prompt']} Candidate {attempt['candidate']} · {attempt['outcome']} · {material['destination']['mode']}.",
                    dict(choice=choice, binding=pending["binding"]),
                )

            with box("actions"):
                for choice, text in [
                    ("APPROVE", "Approve candidate"),
                    ("DENY", "Reject"),
                    ("CHANGES", "Request changes"),
                    ("TESTS", "Request tests"),
                    ("REINVESTIGATE", "Reinvestigate"),
                ]:
                    if choice == "APPROVE" and not packet["independent_approver"]:
                        label(
                            "Another active engineer or administrator must approve this candidate.",
                            "warn",
                        )
                        continue
                    button(
                        text,
                        partial(decide, choice, text),
                        "primary" if choice == "APPROVE" else "secondary",
                    )
        elif pending:
            label("Approval requires current verified evidence. Check the local artifacts.", "warn")
        elif pub["status"] in {"APPROVE", "PUBLISHED"}:
            if pub["status"] == "PUBLISHED":
                label(
                    "Draft recorded. Check the publication outcome for the latest remote status.",
                    "dim",
                )
            elif material["destination"]["mode"] == "preview":
                label(
                    "Preview only. A real draft requires a separately authorized publication target and fresh review.",
                    "dim",
                )
            else:
                label(
                    "Only the designated publisher can submit the bound draft using the GitHub operator command.",
                    "dim",
                )
            link(
                "Delivery and validation", url(api, "tracking", i["id"]), "fact_check", "secondary"
            )
        elif pub["status"] in {"DENY", "CHANGES", "TESTS", "REINVESTIGATE"}:
            label(
                "Publication blocked. Record the requested correction in the conversation for owner reassessment.",
                "warn",
            )
            link("Return to investigation", url(api, "conversation", i["id"]), "forum", "secondary")


async def engineering(api: API, i: Data, attempt: str) -> None:
    if not i.get("repair"):
        return empty(
            "No investigation attached", "A registered engineering run is required.", "code"
        )
    path = f"issues/{i['id']}/agent/runs/{i['repair']}/engineering"
    r = await api.fetch(path)
    attempts = r["attempts"]
    with box("between"):
        with box("actions"):
            badge(
                "Controlled reference"
                if r["provider_profile"] == "fixture"
                else r["provider_profile"],
                "accent",
            )
            badge(r["status"])
        if attempt:
            link("Investigation", url(api, "engineering", i["id"]), "biotech", "secondary")
    if not attempt:
        with box("split"):
            with box("panel"):
                head("Investigation summary")
                label(r["problem"], "prose")
                for field in ("observed", "expected", "scope"):
                    label(human(field), "eyebrow")
                    label(r["objective"][field], "dim")
                for finding in reversed(r["findings"]):
                    if (
                        finding["tool"] == "hypothesis"
                        and isinstance(finding["data"], dict)
                        and finding["data"].get("cause")
                    ):
                        label("Latest hypothesis", "eyebrow")
                        label(finding["data"]["cause"], "dim")
                        break
                if escalation := r.get("escalation"):
                    head("Investigation handoff")
                    label(human(escalation["reason"]), "warn")
                    label(escalation["uncertainty"])
                    label(escalation["next_step"], "dim")
                    fold("Handoff evidence", escalation)
                fold("Classification", r["classification"])
                fold(
                    "Resource usage & blockers",
                    {"usage": r["spend"], "limits": r["limits"], "blockers": r["blockers"]},
                )
            with box("panel"):
                head("Candidate history")
                for a in attempts:
                    with ui.link(
                        target=url(api, "engineering", i["id"], attempt=a["number"])
                    ).classes("between line"):
                        with box(""):
                            label(f"Attempt {a['number']}", "strong")
                            label(short(a["candidate"]) + " · Inspect diff", "muted")
                        badge(a["outcome"])
                label("Baseline  " + r["baseline"], "mono muted")
                if r["receipts"]:
                    receipt(r["receipts"][0])
        for f in r["findings"]:
            with box("panel"):
                head(human(f["tool"] or "Reflection"))
                if f["summary"]:
                    label(f["summary"], "muted")
                if f["reflection"]:
                    details(f["reflection"])
                elif isinstance(f.get("data"), dict) and f["data"].get("cause"):
                    label(f["data"]["cause"], "prose")
                fold("Observation & provenance", {"record": f["data"], "evidence": f["evidence"]})
        if not attempts:
            empty("No candidate", "Inspect the investigation history for blockers.")
        return
    selected = next((a for a in attempts if str(a["number"]) == attempt), None)
    if not selected:
        return empty("Attempt unavailable", "Open a current candidate from the investigation.")
    with box("actions"):
        for a in attempts:
            link(
                f"Attempt {a['number']} · {human(a['outcome'])}",
                url(api, "engineering", i["id"], attempt=a["number"]),
                css="primary" if a == selected else "secondary",
            )
    data = await api.fetch(path + "/attempts/" + selected["id"])
    with box("panel"):
        label("Candidate  " + data["candidate"], "mono")
        if data.get("verification"):
            receipt(data["verification"])
        else:
            badge("Unverified")
        diff_view(data["diff"])
        fold("Hypothesis & proposed change", data["proposal"])
    if selected == attempts[-1]:
        review(api, i, r, selected)
