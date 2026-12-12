"""Retryable batches over immutable originals. No vectors in application search results."""

import time

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.sql import func

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role

from .contracts import Data, safe
from .embeddings import BATCH, Provider, Unavailable, validated
from .models import Embedding
from .sources import Query, corpus
from .store import Store

JOIN = """ FROM corpus c LEFT JOIN memory_vectors v
 ON v.organization_id=:org AND v.issue_id IS NOT DISTINCT FROM c.issue_id AND v.source=c.source
 AND v.source_id=c.id AND v.model=:model AND v.digest=c.fingerprint """


class IndexReport(Data):
    indexed: int
    failures: int
    error: str | None
    more: bool
    duration_ms: float


async def reindex(
    store: Store, provider: Provider, *, rebuild: bool = False, offset: int = 0
) -> IndexReport:
    if not 0 <= offset <= 1000000 or (offset and not rebuild):
        raise Failure(422, "batch_offset")
    async with store.transaction("index") as u:
        u.require(Role.ADMIN, Role.ENGINEER)
        sql, p = corpus(u, Query(mode="timeline", history=True))
        p.update(model=provider.model, offset=offset)
        sql += (
            "SELECT c.* "
            + JOIN
            + " WHERE "
            + ("TRUE" if rebuild else "v.vector IS NULL")
            + " ORDER BY v.error IS NOT NULL,c.source,c.id LIMIT 129 OFFSET :offset"
        )
        if rebuild:
            sql = sql.replace("v.error IS NOT NULL,", "")
        rows = (await u.db.execute(text(sql), p)).mappings().all()
        started = time.perf_counter()
        indexed = failures = 0
        error = None
        for i in range(0, min(128, len(rows)), BATCH):
            batch = rows[i : min(i + BATCH, 128)]
            permitted = []
            for row in batch:
                try:
                    safe(row["body"])
                except Failure:
                    failures += 1
                    error = "sensitive_or_protected"
                    continue
                permitted.append(row)
            if not permitted:
                continue
            failure = None
            try:
                vectors = validated(
                    await provider.embed([r["body"] for r in permitted]), len(permitted)
                )
            except Unavailable as exc:
                error = failure = str(exc)
                failures += len(permitted)
            else:
                indexed += len(permitted)
            for j, r in enumerate(permitted):
                statement = insert(Embedding).values(
                    organization_id=u.org,
                    issue_id=r["issue_id"],
                    source=r["source"],
                    source_id=r["id"],
                    model=provider.model,
                    digest=r["fingerprint"],
                    vector=None if failure else vectors[j],
                    error=failure,
                )
                ex = statement.excluded
                await u.db.execute(
                    statement.on_conflict_do_update(
                        index_elements=["organization_id", "source", "source_id", "model"],
                        set_=dict(
                            digest=ex.digest,
                            vector=ex.vector,
                            error=ex.error,
                            created_at=func.clock_timestamp(),
                        ),
                        where=(Embedding.vector.is_(None) | (Embedding.digest != ex.digest))
                        if failure
                        else None,
                    )
                )
        elapsed = (time.perf_counter() - started) * 1000
        u.metrics.update(
            model=provider.model,
            indexed=indexed,
            failures=failures,
            embedding_ms=elapsed,
            error=error,
        )
        return IndexReport(
            indexed=indexed,
            failures=failures,
            error=error,
            more=len(rows) > 128,
            duration_ms=elapsed,
        )
