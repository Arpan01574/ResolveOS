"""Structured edits always derive from the enrolled baseline."""

from datetime import UTC, datetime
from uuid import UUID, uuid5

from resolveos.core.errors import Failure
from resolveos.memory.contracts import digest as sha
from resolveos.memory.contracts import safe
from resolveos.sandbox.workspace import Files, Workspace, digest, root, substitute

from .contracts import Candidate
from .index import parse
from .models import Attempt, Investigation


def identity(i: Investigation, action: UUID) -> UUID:
    return uuid5(i.id, str(action))


def prepare(
    i: Investigation, action: UUID, files: Files, proposal: Candidate, seen: set[str]
) -> Workspace:
    if i.baseline != proposal.baseline or digest(files) != i.baseline:
        raise Failure(409, "stale_baseline")
    raw = safe(proposal.patch.model_dump_json()).encode()
    updated = substitute(files, raw)
    # Every replacement must identify a unique original fragment. No chained
    # changes against text introduced by another edit in this proposal.
    spans: dict[str, list[tuple[int, int]]] = {}
    for change in proposal.patch.edits:
        original = files[change.path]
        start = original.find(change.before)
        end = start + len(change.before)
        prior = spans.setdefault(change.path, [])
        if original.count(change.before) != 1 or any(start < b and end > a for a, b in prior):
            raise Failure(422, "ambiguous_baseline_edit")
        prior.append((start, end))
    if digest(updated) in seen:
        raise Failure(409, "duplicate_candidate")
    for name, text in updated.items():
        if text != files[name]:
            if text.endswith("\n") != files[name].endswith("\n") or "\r" in text:
                raise Failure(422, "invalid_line_endings")
            parse(name, text)
    wid = identity(i, action)
    draft = Workspace(
        id=wid, issue_id=i.issue_id, created_at=datetime.now(UTC), baseline=files, files=updated
    )
    if len(safe(draft.diff()).encode()) > 3000:
        raise Failure(422, "diff_too_large")
    ws = (
        Workspace.load(wid)
        if (root() / str(wid)).exists()
        else Workspace.create(i.issue_id, identity=wid)
    )
    if ws.issue_id != i.issue_id or ws.baseline != files:
        raise Failure(409, "workspace_changed")
    if ws.status == "CREATED":
        ws.apply(raw)
    if ws.files != updated or ws.patch_id != sha(raw.decode()):
        raise Failure(409, "workspace_changed")
    return ws


def checked(i: Investigation, attempt: Attempt) -> Workspace:
    try:
        ws = Workspace.load(attempt.workspace)
        raw = Candidate.model_validate(attempt.proposal["change"]).patch.model_dump_json()
        if (
            ws.issue_id == i.issue_id
            and ws.id == identity(i, attempt.id)
            and ws.status == "PREPARED"
            and attempt.investigation_id == i.id
            and attempt.actor_id == i.actor_id
            and digest(ws.baseline) == i.baseline
            and digest(ws.files) == attempt.candidate
            and ws.patch_id == attempt.patch == sha(raw)
            and ws.diff() == attempt.diff
            and substitute(ws.baseline, raw.encode()) == ws.files
        ):
            return ws
    except (ValueError, KeyError, OSError):
        pass
    raise Failure(409, "workspace_changed")
