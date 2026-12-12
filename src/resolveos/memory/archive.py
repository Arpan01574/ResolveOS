"""Append-only curated revisions and deterministic source offsets."""

import asyncio
import json
import re
import unicodedata
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator
from sqlalchemy import func, select

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.sandbox.workspace import BASE, bounded
from resolveos.sandbox.workspace import safe as path_check

from .contracts import Approval, Data, Key, Label, digest, safe
from .evidence import document
from .models import Chunk, Document
from .store import Store, Unit


class Submission(Data):
    key: Key
    title: Label
    category: Key
    body: str = Field(min_length=1, max_length=64000)
    format: Literal["md", "txt", "json"] = "md"
    private: bool = True
    approval: Approval = Approval.DRAFT
    starts: AwareDatetime
    ends: AwareDatetime | None = None
    replaces: UUID | None = None

    @model_validator(mode="after")
    def interval(self) -> "Submission":
        if self.ends and self.ends <= self.starts:
            raise ValueError("empty interval")
        safe(self.title)
        safe(self.category)
        safe(self.key)
        return self


class Receipt(Data):
    id: UUID
    version: int
    key: str
    approval: Approval
    starts: datetime
    ends: datetime | None
    digest: str
    candidate_id: UUID | None
    actor_id: UUID
    origin: str
    issue_id: UUID | None
    duplicate: bool = False


class Original(Receipt):
    body: str
    title: str
    created_at: datetime
    replaces: UUID | None


def normalize(data: Submission) -> str:
    body = unicodedata.normalize("NFC", data.body.replace("\r\n", "\n").replace("\r", "\n")).strip()
    if data.format == "json":
        try:
            body = json.dumps(
                json.loads(body), sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2
            )
        except (ValueError, RecursionError) as exc:
            raise Failure(422, "invalid_json") from exc
    if not body or len(body.encode()) > 65536:
        raise Failure(422, "invalid_size")
    return safe(body)


def split(body: str, target: int = 225, overlap: int = 32) -> list[Chunk]:
    if not 64 <= target <= 254 or not 0 <= overlap < target // 3:
        raise Failure(422, "chunk_bounds")
    headings = list(re.finditer(r"(?m)^#{1,6} (.+)$", body))
    sections = {0: ""}
    sections.update({m.start(): m.group(1)[:120] for m in headings})
    result: list[Chunk] = []
    # One UTF-8 byte per token is a conservative WordPiece bound. Preserve exact offsets.
    boundaries = [*sections, len(body)]
    for start, end in zip(boundaries, boundaries[1:], strict=False):
        cursor = start
        while cursor < end:
            segment = (
                body[cursor : min(end, cursor + target)].encode()[:target].decode(errors="ignore")
            )
            if cursor + len(segment) < end:
                for separator in ("\n\n", "\n", " "):
                    boundary = segment.rfind(separator)
                    if boundary > len(segment) * 0.62:
                        segment = segment[: boundary + len(separator)]
                        break
            stop = cursor + len(segment)
            if segment.strip():
                result.append(
                    Chunk(
                        ordinal=len(result),
                        heading=sections[start],
                        start=cursor,
                        stop=stop,
                        body=segment,
                        tokens=len(segment.encode()),
                        digest=digest(segment),
                    )
                )
            if len(result) > 512:
                raise Failure(422, "too_many_chunks")
            if stop == end:
                break
            back = len(segment.encode()[-overlap:].decode(errors="ignore")) if overlap else 0
            cursor = stop - back
            # Avoid introducing a different word or number at an overlap boundary.
            if back and not body[cursor - 1].isspace():
                while cursor < stop and not body[cursor].isspace():
                    cursor += 1
    return result


def crm(name: str) -> Submission:
    if name not in ("operations.md", "requests.md"):
        raise Failure(422, "source_not_allowed")
    try:
        path = path_check(path_check(BASE) / "business_docs") / name
        body = bounded(path, 65536).decode().replace("\r\n", "\n").strip()
    except (OSError, ValueError) as exc:
        raise Failure(422, "unsafe_document") from exc
    approved = name == "operations.md"
    expected = (
        "bd1994c27c9d5493938406353e0560a670fb5d09363f1f0c42289504a5701b4e"
        if approved
        else "e0892506ffef4dfe53b29efe5a5e733af1e532ed7ddf2f7d8680291c4942be28"
    )
    if digest(body) != expected:
        raise Failure(409, "source_review_required")
    return Submission(
        key="crm." + name,
        title=body.splitlines()[0],
        category="policy" if approved else "requirement",
        body=body,
        private=False,
        approval=Approval.APPROVED if approved else Approval.DRAFT,
        starts=datetime(2025, 1, 1, tzinfo=UTC) if approved else datetime(2026, 2, 12, tzinfo=UTC),
    )


async def ingest(u: Unit, data: Submission, origin: str, candidate: UUID | None = None) -> Receipt:
    u.require(Role.ADMIN)
    body = normalize(data)
    issue = u.issue if data.private else None
    # Serialize publications of the same stable identity across all issues.
    await u.db.execute(
        select(func.pg_advisory_xact_lock(func.hashtext(f"{u.org}/{issue}/{data.key}")))
    )
    base = (
        select(Document)
        .where(
            Document.organization_id == u.org, Document.issue_id == issue, Document.key == data.key
        )
        .order_by(Document.version.desc())
        .limit(1)
    )
    last = await u.db.scalar(base)
    if last and (
        last.digest,
        last.approval,
        last.starts,
        last.ends,
        last.title,
        last.category,
        last.origin,
        last.candidate_id,
    ) == (
        digest(body),
        data.approval,
        data.starts,
        data.ends,
        data.title,
        data.category,
        origin,
        candidate,
    ):
        return Receipt.model_validate(last).model_copy(update={"duplicate": True})
    if last and (last.category != data.category or last.origin != origin):
        raise Failure(409, "source_changed")
    authoritative = await u.db.scalar(
        base.where(Document.approval.in_([Approval.APPROVED, Approval.REVOKED]))
    )
    if data.approval in (Approval.APPROVED, Approval.REVOKED):
        if data.replaces != (authoritative.id if authoritative else None) or (
            authoritative and data.starts < authoritative.starts
        ):
            raise Failure(409, "approval_lineage")
        if data.approval == Approval.REVOKED and not authoritative:
            raise Failure(409, "nothing_to_revoke")
    elif data.replaces:
        raise Failure(409, "draft_cannot_replace")
    chunks = await asyncio.to_thread(split, body)
    doc = await u.insert(
        Document(
            organization_id=u.org,
            actor_id=u.actor,
            issue_id=issue,
            key=data.key,
            title=data.title,
            version=last.version + 1 if last else 1,
            category=data.category,
            origin=origin,
            body=body,
            digest=digest(body),
            approval=data.approval,
            starts=data.starts,
            ends=data.ends,
            replaces=data.replaces,
            candidate_id=candidate,
        )
    )
    for chunk in chunks:
        chunk.organization_id = u.org
        chunk.document_id = doc.id
    u.db.add_all(chunks)
    await u.db.flush()
    u.metrics["chunks"] = len(chunks)
    return Receipt.model_validate(doc)


class Archive:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def publish(self, data: Submission) -> Receipt:
        async with self.store.transaction("publish", write=True) as u:
            if data.key.startswith(("crm.", "lesson.", "prd.")):
                raise Failure(422, "reserved_key")
            return await ingest(u, data, "curator")

    async def load_crm(self, name: str) -> Receipt:
        async with self.store.transaction("crm", write=True) as u:
            u.require(Role.ADMIN)
            data = await asyncio.to_thread(crm, name)
            return await ingest(u, data, "business_docs/" + name)

    async def original(self, ref: UUID) -> Original:
        async with self.store.transaction("original") as u:
            return Original.model_validate(await document(u, ref))
