"""Internal facade. Bind a verified principal, never identities from model arguments."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role

from .archive import Archive, Receipt, Submission, ingest
from .context import Bytes, Context, Counter, Window, assemble, page_in
from .contracts import Approval, Data, Kind, Source, State, Text
from .core import Item, WorkingMemory, add
from .embeddings import LOCAL, Provider
from .evidence import EvidenceService
from .index import IndexReport, reindex
from .models import Document, Evidence, Record
from .retrieval import Ranking, Results, search
from .sources import Hit, Query
from .store import Store


class Lesson(Data):
    evidence_id: UUID
    takeaway: Text
    category: Literal["observation", "investigation", "feedback", "execution"] = "investigation"


class PageRequest(Data):
    refs: tuple[UUID, ...] = Field(min_length=1, max_length=12)


class PinRequest(Data):
    ref: UUID
    reason: str = Field(min_length=1, max_length=120)


def reviewable(evidence: Evidence) -> bool:
    if evidence.source == Source.EVENT:
        return False
    if evidence.source == Source.EXECUTION:
        # Only admin imports carry a workspace UUID. Protected graph receipts
        # carry a profile name and must never be republished as lessons.
        try:
            UUID(evidence.scope_note)
        except ValueError:
            return False
    return True


class MemoryManager:
    def __init__(
        self,
        store: Store,
        provider: Provider = LOCAL,
        ranking: Ranking | None = None,
        counter: Counter | None = None,
    ) -> None:
        self.store = store
        self.core = WorkingMemory(store)
        self.archive = Archive(store)
        self.evidence = EvidenceService(store)
        self.provider = provider
        self.ranking = ranking or Ranking()
        self.counter = counter or Bytes()

    async def index(self, *, rebuild: bool = False, offset: int = 0) -> IndexReport:
        return await reindex(self.store, self.provider, rebuild=rebuild, offset=offset)

    async def search(self, q: Query) -> Results:
        async with self.store.transaction("search") as u:
            return await search(u, q, self.provider, self.ranking)

    async def page(self, refs: tuple[UUID, ...]) -> list[Hit]:
        request = PageRequest(refs=refs)
        async with self.store.transaction("page") as u:
            return await page_in(u, request.refs)

    async def request_pin(self, request: PinRequest) -> Item:
        return await self.core.pin(request.ref, request.reason)

    async def context(self, w: Window) -> Context:
        async with self.store.transaction("context", write=True) as u:
            return await assemble(u, w, self.provider, self.ranking, self.counter)

    async def propose_lesson(self, data: Lesson) -> Item:
        async with self.store.transaction("lesson", write=True) as u:
            u.require(Role.ENGINEER, Role.ADMIN)
            e = await u.get(Evidence, data.evidence_id)
            if not reviewable(e):
                raise Failure(403, "audit_private")
            if (data.category == "execution") != (e.source == Source.EXECUTION):
                raise Failure(422, "incorrect_source")
            body = f"{data.category} ({e.outcome or e.source}) {data.takeaway}"
            if len(body) > 1200:
                raise Failure(422, "lesson_size")
            current = await u.db.scalar(
                u.scoped(Record).where(
                    Record.kind == Kind.CANDIDATE, Record.evidence_id == e.id, Record.body == body
                )
            )
            return Item.model_validate(current or await add(u, Kind.CANDIDATE, body, e.id))

    async def promote(self, ref: UUID) -> Receipt:
        async with self.store.transaction("promote", write=True) as u:
            u.require(Role.ADMIN)
            candidate = await u.get(Record, ref)
            if candidate.kind != Kind.CANDIDATE or not candidate.evidence_id:
                raise Failure(422, "not_candidate")
            e = await u.get(Evidence, candidate.evidence_id)
            existing = await u.db.scalar(
                select(Document).where(
                    Document.organization_id == u.org,
                    Document.issue_id == u.issue,
                    Document.candidate_id == ref,
                )
            )
            if existing:
                return Receipt.model_validate(existing).model_copy(update={"duplicate": True})
            if not reviewable(e) or candidate.state != State.UNVERIFIED:
                raise Failure(409, "review_blocked")
            data = Submission(
                key="lesson." + ref.hex,
                title="Reviewed investigation lesson",
                category="lesson",
                body=candidate.body,
                starts=datetime.now(UTC),
                private=True,
                approval=Approval.APPROVED,
            )
            receipt = await ingest(u, data, "review", ref)
            candidate.state = State.SUPPORTED
            await u.log("promote", candidate, reason=str(receipt.id))
            return receipt
