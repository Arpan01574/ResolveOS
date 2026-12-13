"""Reviewed public aggregates only. Never load operator scenarios or model inputs here."""

from typing import NamedTuple


class Result(NamedTuple):
    name: str
    kind: str
    measure: str
    context: str
    revision: str
    source: str


REPORTS = (
    Result(
        "Dashboard intake",
        "Live · escalated",
        "2 tools executed",
        "A question was answered. The dashboard and payment audit ran. Two verifier responses failed schema validation.",
        "13 Dec 2026",
        "dashboard_20261213_01",
    ),
    Result(
        "Regression",
        "Software",
        "477 passed",
        "475 existing checks and two new quota checks. Zero skipped.",
        "779bad8",
        "tests",
    ),
    Result(
        "Memory retrieval",
        "Local ONNX",
        "0.9167 recall",
        "20 questions. Semantic and hybrid tied on recall. Semantic ranked answers earlier on average.",
        "8a1e913",
        "memory",
    ),
    Result(
        "Agent retrieval",
        "Registered tool",
        "12 of 12",
        "Automatic retrieval found all 12 sources in the first three hits.",
        "8a1e913",
        "retrieval",
    ),
    Result(
        "Investigation",
        "Scripted runtime",
        "24 passed",
        "29 tool calls, one intended failure and three committed labels. Decisions came from fixtures.",
        "8a1e913",
        "agent",
    ),
    Result(
        "Engineering",
        "Contracts",
        "52 passed",
        "Workflow and rejection paths with a controlled execution transport.",
        "28410c7",
        "engineering",
    ),
    Result(
        "Protected repair",
        "Docker",
        "3 of 3",
        "Two reference repairs and one controlled recovery. A deliberately incomplete edit failed two checks.",
        "8a1e913",
        "protected",
    ),
    Result(
        "Product",
        "Contracts",
        "24 passed",
        "Synthetic stakeholder decisions, PRD revisions and ticket release.",
        "8a1e913",
        "product",
    ),
    Result(
        "Ownership",
        "Contracts",
        "25 passed",
        "Five reminders and two reopenings. No duplicate notices among 137.",
        "8a1e913",
        "flow",
    ),
    Result(
        "Owner dispatch",
        "Contracts",
        "9 passed",
        "Scoped queueing, disclosure, stale state, specialist routing and rejection of unapproved delivery.",
        "8a1e913",
        "continuation",
    ),
    Result(
        "Security and reliability",
        "Guard",
        "119 passed",
        "Local access, failure, recovery and authority checks across overlapping suites.",
        "8a1e913",
        "guard",
    ),
    Result(
        "Browser journeys",
        "Chrome",
        "12 verified",
        "Synthetic sessions across four roles. Desktop, tablet and mobile layouts.",
        "8a1e913",
        "browser · Chrome exercises and viewport checks",
    ),
    Result(
        "Live classification",
        "Blocked",
        "No committed label",
        "The evidence check failed before a label could be committed. Scripted labels are reported separately.",
        "13 Dec 2026",
        "dashboard_20261213_01",
    ),
    Result(
        "Live product reasoning",
        "Blocked",
        "Unverified",
        "No live discovery, independent PRD quality grade or real stakeholder acceptance.",
        "28410c7",
        "acceptance",
    ),
    Result(
        "Autonomous repair",
        "Blocked",
        "No candidate",
        "No model-authored candidate, independent live review or model-led recovery.",
        "28410c7",
        "acceptance",
    ),
    Result(
        "Unseen problems",
        "Blocked",
        "0 of 4 run",
        "Held-out reports remain unattempted after the dashboard escalation.",
        "28410c7",
        "acceptance",
    ),
)
