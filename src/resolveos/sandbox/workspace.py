"""Exact allowlist snapshots. Candidate contents remain data on the host."""

import difflib
import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

BASE = Path("sample_crm")
EDITABLE = ("collection_crm/analytics.py", "collection_crm/dialer.py", "collection_crm/main.py")
EXPORT = (
    *EDITABLE,
    "collection_crm/config.py",
    "collection_crm/__init__.py",
    "collection_crm/__main__.py",
    "__init__.py",
    "README.md",
    "business_docs/operations.md",
    "business_docs/requests.md",
    "tests/test_window.py",
)
FILE_LIMIT = 65536
PATCH_LIMIT = 32768
OUTPUT_LIMIT = 12000
type Files = dict[str, str]


def root() -> Path:
    # Existing installations keep their receipts until the operator moves the whole store.
    legacy = Path("sandbox_artifacts")
    default = legacy if os.path.lexists(legacy) else Path(".local-tools/artifacts")
    folder = Path(os.environ.get("RESOLVEOS_ARTIFACTS", default)).absolute()
    for part in [*folder.parents, folder]:
        if part.is_symlink() or part.is_junction():
            raise ValueError("Unsafe artifact path")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def safe(path: Path) -> Path:
    if path.is_symlink() or path.is_junction():
        raise ValueError("Link rejected")
    return path


def capacity() -> int:
    """Bound new allocations. Never traverse links or unknown deep trees."""
    ceiling = int(os.getenv("RESOLVEOS_STORAGE_MIB", "1024"))
    if not 4 <= ceiling <= 65536:
        raise ValueError("Invalid storage ceiling")
    total = entries = 0
    queue = [(root(), 0)]
    while queue:
        directory, level = queue.pop()
        for child in directory.iterdir():
            entries += 1
            safe(child)
            if entries > 50000 or level > 6:
                raise ValueError("Artifact inventory limit")
            if child.is_dir():
                queue.append((child, level + 1))
            else:
                total += child.stat().st_size
            if total + 3 * 1024**2 > ceiling * 1024**2:
                raise ValueError("Artifact capacity reached")
    return total


def bounded(path: Path, limit: int) -> bytes:
    if not safe(path).is_file() or path.stat().st_nlink != 1:
        raise ValueError("Expected a regular private file")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit or b"\x00" in data:
        raise ValueError("Binary or oversized input")
    return data


def snapshot() -> Files:
    files = {}
    for name in sorted(EXPORT):
        file = safe(BASE)
        for part in name.split("/"):
            file = safe(file / part)
        files[name] = bounded(file, FILE_LIMIT).decode().replace("\r\n", "\n")
    return files


def digest(files: Files) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def atomic(path: Path, data: str) -> None:
    safe(path)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


class Edit(BaseModel, extra="forbid", strict=True):
    path: str
    before: str = Field(min_length=1)
    after: str


class Patch(BaseModel, extra="forbid", strict=True):
    edits: list[Edit] = Field(min_length=1, max_length=8)


def substitute(original: Files, data: bytes) -> Files:
    if not 0 < len(data) <= PATCH_LIMIT:
        raise ValueError("Invalid patch size")
    patch = Patch.model_validate_json(data.decode("utf8"))
    files = original.copy()
    for change in patch.edits:
        name = change.path
        if name not in EDITABLE or files[name].count(change.before) != 1:
            raise ValueError("Protected file or ambiguous edit")
        content = files[name].replace(change.before, change.after, 1)
        if len(content.encode()) > FILE_LIMIT or any(
            ord(c) < 32 and c not in "\n\t" for c in content
        ):
            raise ValueError("Binary or oversized source")
        files[name] = content
    if files == original:
        raise ValueError("Empty patch")
    return files


class Workspace(BaseModel, extra="forbid"):
    id: UUID
    created_at: datetime
    issue_id: UUID | None = None
    baseline: Files
    files: Files
    patch_id: str | None = None
    status: Literal["CREATED", "PREPARED", "DISCARDED"] = "CREATED"

    @property
    def folder(self) -> Path:
        return safe(root() / str(self.id))

    def metadata(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={"baseline", "files"}) | dict(
            baseline_digest=digest(self.baseline), candidate_digest=digest(self.files)
        )

    @classmethod
    def create(cls, issue_id: UUID | None = None, *, identity: UUID | None = None) -> "Workspace":
        capacity()
        files = snapshot()
        obj = cls(
            id=identity or uuid4(),
            created_at=datetime.now(UTC),
            issue_id=issue_id,
            baseline=files,
            files=files.copy(),
        )
        obj.folder.mkdir(mode=0o700)
        obj.save()
        return obj

    @classmethod
    def load(cls, uid: UUID) -> "Workspace":
        path = safe(root() / str(UUID(str(uid)))) / "workspace.json"
        obj = cls.model_validate_json(bounded(path, 2_000_000))
        if (
            obj.id != uid
            or obj.status == "DISCARDED"
            or obj.baseline != snapshot()
            or set(obj.files) != set(EXPORT)
        ):
            raise ValueError("Inactive or stale snapshot")
        for name, value in obj.files.items():
            if len(value.encode()) > FILE_LIMIT or (
                name not in EDITABLE and value != obj.baseline[name]
            ):
                raise ValueError("Invalid snapshot")
        return obj

    def save(self) -> None:
        atomic(self.folder / "workspace.json", self.model_dump_json())

    def apply(self, data: bytes) -> None:
        if self.status != "CREATED":
            raise ValueError("Create a clean attempt")
        updated = substitute(self.baseline, data)
        new = self.model_copy(
            update=dict(files=updated, patch_id=hashlib.sha256(data).hexdigest(), status="PREPARED")
        )
        new.save()
        self.files, self.status, self.patch_id = updated, new.status, new.patch_id

    def diff(self) -> str:
        return "".join(
            line
            for name in sorted(EDITABLE)
            for line in difflib.unified_diff(
                self.baseline[name].splitlines(True),
                self.files[name].splitlines(True),
                fromfile="a/" + name,
                tofile="b/" + name,
            )
        )

    def inspect(self, action: str, term: str = "", offset: int = 0) -> dict[str, Any]:
        if self.status == "DISCARDED":
            raise ValueError("Inactive workspace")
        if offset < 0:
            raise ValueError("Negative offset")
        match action:
            case "files":
                return {"files": sorted(self.files), "truncated": False}
            case "read":
                if term not in EXPORT:
                    raise ValueError("Unknown source")
                output = self.files[term]
            case "diff":
                output = self.diff()
            case "search":
                if not 1 <= len(term) <= 128:
                    raise ValueError("Invalid search term")
                hits = []
                for name in sorted(self.files):
                    for n, line in enumerate(self.files[name].splitlines(), 1):
                        if term.casefold() in line.casefold():
                            hits.append((name, n, line[:240]))
                            if len(hits) > 50:
                                return {"hits": hits[:50], "truncated": True}
                return {"hits": hits, "truncated": False}
            case _:
                raise ValueError("Unknown operation")
        return dict(
            text=output[offset : offset + OUTPUT_LIMIT],
            truncated=len(output) > offset + OUTPUT_LIMIT,
        )

    def discard(self) -> None:
        self.status = "DISCARDED"
        # Keep provenance while removing both copies of the source from disk.
        atomic(self.folder / "workspace.json", json.dumps(self.metadata()))
