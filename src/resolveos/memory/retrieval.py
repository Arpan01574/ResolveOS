"""Permission predicates and effective-time selection precede every rank and count."""

import re
import time
from typing import Literal
from uuid import UUID

from pydantic import Field
from sqlalchemy import or_, text

from .contracts import Data
from .embeddings import Provider, Unavailable, validated
from .index import JOIN
from .models import Conflict
from .sources import EXACT, Hit, Query, corpus, hit, timeline
from .store import Unit


class Ranking(Data):
    k: int = Field(60, ge=1, le=1000)
    threshold: float = Field(0.25, ge=-1, le=1)
    candidates: int = Field(25, ge=1, le=100)
    prefer_authority: bool = True
    recent_ties: bool = True


class Results(Data):
    request: Query
    hits: list[Hit]
    quality: Literal["sufficient", "insufficient", "degraded", "ambiguous", "conflicting", "stale"]
    semantic: Literal["unused", "unavailable", "partial", "complete"] = "unused"
    error: str | None = None
    corrected: bool = False
    conflicts: list[UUID] = []
    duration_ms: float = 0


def fuse(lists: dict[str, list[Hit]], config: Ranking) -> list[Hit]:
    unique: dict[UUID, Hit] = {}
    for mode, hits in lists.items():
        seen = set()
        for i, h in enumerate(hits, 1):
            if h.id in seen:
                continue
            seen.add(h.id)
            old = unique.get(h.id, h)
            unique[h.id] = old.model_copy(
                update={
                    mode: i,
                    "score": old.score + 1 / (config.k + i),
                    "similarity": h.similarity if mode == "semantic" else old.similarity,
                }
            )
    return sorted(
        unique.values(),
        key=lambda h: (
            -h.score,
            -(config.prefer_authority and h.state in ("approved", "verified")),
            -h.occurred.timestamp() if config.recent_ties else 0,
            h.body,
            h.id,
        ),
    )


def lexical(value: str) -> str:
    common = {
        "an",
        "a",
        "why",
        "what",
        "which",
        "the",
        "of",
        "to",
        "s",
        "t",
        "can",
        "is",
        "in",
        "and",
        "for",
        "are",
        "how",
        "do",
        "does",
        "at",
        "we",
        "when",
        "my",
        "i",
        "did",
    }
    words = [w for w in re.findall(r"[^\W_]+", value.lower()) if w not in common]
    return " | ".join(dict.fromkeys(words[:40]))


async def search(u: Unit, q: Query, provider: Provider, ranking: Ranking) -> Results:
    start = time.perf_counter()
    sql, p = corpus(u, q)
    p.update(model=provider.model, terms=lexical(q.query))
    pools: dict[str, list[Hit]] = {}
    result = Results(request=q, hits=[], quality="insufficient")
    error = None
    corrected = False
    semantic: Literal["unused", "unavailable", "partial", "complete"] = "unused"
    if q.mode in ("timeline", "recent", "exact"):
        hits = await timeline(u, q)
    else:
        count = min(100, max(q.limit + q.offset, ranking.candidates))

        async def fetch(statement: str) -> list[Hit]:
            rows = await u.db.execute(text(sql + statement + " LIMIT :cap"), {**p, "cap": count})
            return [hit(r) for r in rows.mappings()]

        if q.mode != "lexical":
            coverage = (
                await u.db.execute(text(sql + " SELECT count(*),count(v.vector) " + JOIN), p)
            ).one()
            if coverage[0] != coverage[1]:
                semantic = "partial" if coverage[1] else "unavailable"
                error = "index_incomplete"
            else:
                semantic = "complete"
            if coverage[1]:
                before = time.perf_counter()
                try:
                    vector = validated(await provider.embed([q.query]), 1)[0]
                except Unavailable as exc:
                    semantic = "unavailable"
                    error = str(exc)
                else:
                    p["vector"] = str(vector)
                    pools["semantic"] = await fetch(
                        """SELECT c.*,1-(v.vector <=> CAST(:vector AS vector)) AS similarity """
                        + JOIN
                        + " WHERE v.vector IS NOT NULL ORDER BY similarity DESC,c.fingerprint,c.id"
                    )
                u.metrics.update(
                    embedding_ms=(time.perf_counter() - before) * 1000, model=provider.model
                )
        if (q.mode != "semantic" or semantic == "unavailable") and p["terms"]:
            pools[
                "lexical"
            ] = await fetch("""SELECT *,ts_rank_cd(to_tsvector('simple',body),to_tsquery('simple',:terms)) AS relevance
            FROM corpus WHERE to_tsvector('simple',body) @@ to_tsquery('simple',:terms)
            ORDER BY relevance DESC,fingerprint,id""")
        if q.mode == "hybrid" and re.fullmatch(r"[\w.-]+", q.query):
            pools["exact"] = await fetch(
                "SELECT * FROM corpus WHERE " + EXACT + " ORDER BY fingerprint,id"
            )
        ranked = fuse(pools, ranking)
        if q.mode == "hybrid" and not any(
            h.lexical or h.exact or (h.similarity is not None and h.similarity >= ranking.threshold)
            for h in ranked
        ):
            pools["exact"] = await fetch(
                "SELECT * FROM corpus WHERE " + EXACT + " ORDER BY occurred DESC,id"
            )
            corrected = True
            ranked = fuse(pools, ranking)
        hits = ranked[q.offset : q.offset + q.limit]

    ids = [h.id for h in hits if h.source == "record"]
    conflicts = []
    if ids:
        conflicts = list(
            await u.db.scalars(
                u.scoped(Conflict)
                .with_only_columns(Conflict.id)
                .where(
                    Conflict.resolution.is_(None),
                    or_(Conflict.left_id.in_(ids), Conflict.right_id.in_(ids)),
                )
                .limit(100)
            )
        )
    if conflicts:
        quality = "conflicting"
    elif error:
        quality = "degraded"
    elif not hits:
        quality = "insufficient"
    elif any(h.active is False for h in hits):
        quality = "stale"
    elif q.mode in ("hybrid", "semantic") and not any(
        h.lexical or h.exact or (h.similarity is not None and h.similarity >= ranking.threshold)
        for h in hits
    ):
        quality = "ambiguous"
    else:
        quality = "sufficient"
    elapsed = (time.perf_counter() - start) * 1000
    u.metrics.update(
        mode=q.mode,
        quality=quality,
        returned=len(hits),
        candidates=sum(map(len, pools.values())),
        retrieval_ms=elapsed,
    )
    return result.model_copy(
        update=dict(
            hits=hits,
            quality=quality,
            semantic=semantic,
            error=error,
            corrected=corrected,
            conflicts=conflicts,
            duration_ms=elapsed,
        )
    )
