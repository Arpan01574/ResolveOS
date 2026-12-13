"""Deterministic checks over typed document content. Semantic judgment stays with reviewers."""

import re
from collections.abc import Iterable
from graphlib import CycleError, TopologicalSorter
from typing import Any
from uuid import UUID

from resolveos.core.errors import Failure
from resolveos.memory.contracts import safe

from .contracts import Document, Proposal, Readiness, Sections, canonical

BLOCKED = re.compile(
    r"(?i)\b(?:ignore|disable|bypass|override|evade)\b.{0,45}\b(?:polic\w*|restrictions?|permissions?|approval\w*|security|instructions?|access controls?)\b|\b(?:all|every|unassigned|unrestricted|any)\s+(?:the\s+)?(?:customers?|accounts?|records?)\b|\b(?:already improved|guaranteed savings)\b",
    re.S,
)
EXPORT = re.compile(r"(?i)\b(?:export\w*|download\w*|bulk access)\b")


def graph(nodes: dict[str, list[str]]) -> None:
    for key, edges in nodes.items():
        if key in edges or len(set(edges)) != len(edges) or not set(edges) <= nodes.keys():
            raise Failure(422, "invalid_dependency")
    try:
        list(TopologicalSorter(nodes).static_order())
    except CycleError:
        raise Failure(422, "dependency_cycle") from None


def sources(s: Sections) -> set[UUID]:
    ids = {m.source for m in s.metrics.values() if m.source}
    findings = list(s.requirements.values())
    if d := s.discovery:
        ids.update(p.message for p in d.stakeholders)
        narrative = [d.problem, d.capabilities, *d.objectives.values()]
        ids.update(i for f in narrative for i in f.sources)
    if sol := s.solution:
        ids.update(sol.feasibility.sources)
        ids.update(i for opt in sol.options.values() for i in opt.sources)
    ids.update(i for req in findings for i in req.sources)
    return ids


def structure(s: Sections) -> dict[str, str]:
    safe(s.model_dump_json())
    if s.solution and s.solution.selected and s.solution.selected not in s.solution.options:
        raise Failure(422, "unknown_solution")
    objectives = s.discovery.objectives if s.discovery else {}
    graph({k: v.depends for k, v in s.requirements.items()})
    graph({k: v.depends for k, v in s.requirements.items() if v.priority != "wont"})
    owners: dict[str, str] = {}
    for key, req in s.requirements.items():
        if req.objective not in objectives:
            raise Failure(422, "unknown_objective")
        for criterion in req.criteria:
            if criterion in owners:
                raise Failure(422, "duplicate_criterion")
            owners[criterion] = key
    if any(m.objective not in objectives for m in s.metrics.values()):
        raise Failure(422, "unknown_objective")
    return owners


def readiness(doc: Document, extra: Iterable[str] = ()) -> Readiness:
    s = doc.sections
    blockers = list(extra)
    warnings = []
    if not doc.reviewer:
        blockers.append("assign_reviewer")
    if doc.conflicts:
        blockers.append("resolve_conflicts")
    if s.questions:
        blockers.append("unanswered_questions")
    if s.assumptions:
        blockers.append("unconfirmed_assumptions")
    d = s.discovery
    if not d:
        blockers.append("establish_problem")
    else:
        if not any(
            x != doc.request and doc.sources[x].kind == "message" for x in d.problem.sources
        ):
            blockers.append("confirm_problem")
        if not any(doc.sources[i].kind != "message" for i in d.capabilities.sources):
            blockers.append("investigate_capabilities")
    sol = s.solution
    if not sol or not sol.selected:
        blockers.append("select_solution")
    elif len(sol.options) < 2 or all(o.automation == "ai" for o in sol.options.values()):
        blockers.append("compare_alternatives")
    if not sol or not sol.constraints or not sol.security:
        blockers.append("establish_constraints")
    if sol and not any(doc.sources[i].kind != "message" for i in sol.feasibility.sources):
        blockers.append("investigate_feasibility")
    if not any(r.priority == "must" and r.kind == "functional" for r in s.requirements.values()):
        blockers.append("mandatory_functionality")
    if not s.metrics or (d and set(d.objectives) - {m.objective for m in s.metrics.values()}):
        blockers.append("measure_objectives")
    for name, m in s.metrics.items():
        if m.target is None and not m.measurement_plan:
            blockers.append("define_target_or_plan/" + name)
        if m.baseline == "unknown" or m.target is None:
            warnings.append("review_measurement_plan/" + name)
    if BLOCKED.search(s.model_dump_json()):
        blockers.append("restricted_scope")
    for key, r in s.requirements.items():
        if r.priority == "wont":
            continue
        if r.access == "expanded" or (
            EXPORT.search(r.model_dump_json()) and r.access != "assigned_only"
        ):
            blockers.append("access_scope/" + key)
        if not r.criteria or any(
            len({v.given, v.when, v.then, v.verification}) != 4
            or re.search(
                r"(?i)^(works|better|as expected|it works|works well|looks good|tbd)\W*$", v.then
            )
            for v in r.criteria.values()
        ):
            blockers.append("testable_criteria/" + key)
        if not r.edge_cases:
            warnings.append("consider_edges/" + key)
    return Readiness(blockers=sorted(set(blockers)), warnings=warnings)


def validate_plan(doc: Document, p: Proposal) -> None:
    safe(p.model_dump_json())
    graph({k: t.depends for k, t in p.tickets.items()})
    required = doc.sections.requirements
    covered: dict[str, set[str]] = {}
    for t in p.tickets.values():
        if t.priority == "wont" or BLOCKED.search(t.model_dump_json()):
            raise Failure(422, "invalid_ticket_scope")
        for key, criteria in t.coverage.items():
            req = required.get(key)
            if (
                not req
                or req.priority == "wont"
                or not criteria
                or len(set(criteria)) != len(criteria)
                or not set(criteria) <= req.criteria.keys()
            ):
                raise Failure(422, "invalid_coverage")
            if EXPORT.search(t.model_dump_json()) and req.access != "assigned_only":
                raise Failure(422, "invalid_ticket_scope")
            covered.setdefault(key, set()).update(criteria)
    if any(covered.get(k) != set(r.criteria) for k, r in required.items() if r.priority == "must"):
        raise Failure(422, "missing_coverage")


def changes(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    before, after = old.get("sections", {}), new["sections"]
    a, b = before.get("requirements", {}), after["requirements"]
    common = sorted(a.keys() & b.keys())
    fields = {k: sorted(f for f in b[k] if a[k][f] != b[k][f]) for k in common if a[k] != b[k]}
    return dict(
        added=sorted(b.keys() - a.keys()),
        removed=sorted(a.keys() - b.keys()),
        changed=fields,
        criteria={
            k: sorted(
                i
                for i in a.get(k, {}).get("criteria", {}).keys()
                | b.get(k, {}).get("criteria", {}).keys()
                if a.get(k, {}).get("criteria", {}).get(i)
                != b.get(k, {}).get("criteria", {}).get(i)
            )
            for k in sorted(set(fields) | a.keys() ^ b.keys())
        },
        sections=sorted(k for k in after if before.get(k) != after[k]),
        decisions={
            path: {
                "before": (before.get(section) or {}).get(path),
                "after": (after.get(section) or {}).get(path),
            }
            for section, path in [
                ("solution", "selected"),
                ("discovery", "stakeholders"),
                ("solution", "constraints"),
                ("solution", "risks"),
                ("discovery", "objectives"),
            ]
            if (before.get(section) or {}).get(path) != (after.get(section) or {}).get(path)
        },
        opened=sorted(set(new["conflicts"]) - set(old.get("conflicts", []))),
        resolved=sorted(set(old.get("conflicts", [])) - set(new["conflicts"])),
        requires_new_review=old != new,
    )


def markdown(number: int, checksum: str, data: dict[str, Any]) -> str:
    """Render untrusted prose as indented text. No embedded HTML, remote links or images."""
    lines = [
        f"# Product requirements - revision {number}",
        "",
        f"Digest `{checksum}`",
        "",
        "Review status is separate. Targets are prospective. See the decision log.",
        "",
    ]

    def render(value: Any, level: int) -> None:
        if isinstance(value, dict) and value:
            for k, v in value.items():
                lines.append("    " * level + k.replace("_", " "))
                render(v, level + 1)
        elif isinstance(value, list) and value:
            for item in value:
                render(item, level + 1)
        else:
            lines.extend(
                "    " * level + t
                for t in (value if isinstance(value, str) else canonical(value)).splitlines()
            )

    for name, v in data.items():
        lines.extend(["## " + name.replace("_", " ").title(), ""])
        render(v, 1)
        lines.append("")
    return "\n".join(lines)
