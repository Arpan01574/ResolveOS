"""One permission-scoped corpus for history, indexing and ranked retrieval."""

from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, model_validator
from sqlalchemy import text

from resolveos.auth.permissions import Permission
from resolveos.core.errors import Failure

from .contracts import Approval, Data, Label, Page, safe
from .store import SHARED_KINDS, SHARED_SOURCES, Unit


class Query(Page):
    query: str = Field("", max_length=500)
    tier: Literal["archive", "recall", "both"] = "both"
    mode: Literal["exact", "recent", "timeline", "lexical", "semantic", "hybrid"] = "hybrid"
    source: Label | None = None
    category: Label | None = None
    state: Label | None = None
    visibility: Literal["organization", "issue"] | None = None
    approval: Approval | None = None
    version: int | None = Field(None, ge=1)
    history: bool = False
    as_of: AwareDatetime | None = None
    after: AwareDatetime | None = None
    before: AwareDatetime | None = None
    policy: bool = False

    @model_validator(mode="after")
    def check(self) -> "Query":
        safe(self.query)
        if self.mode in ("lexical", "semantic", "hybrid") and self.offset + self.limit > 100:
            raise ValueError("ranking window exceeds 100")
        if self.mode not in ("recent", "timeline") and not self.query.strip():
            raise ValueError("query required")
        if self.after and self.before and self.before <= self.after:
            raise ValueError("time range")
        if self.policy and (
            self.history or self.tier == "recall" or self.approval not in (None, Approval.APPROVED)
        ):
            raise ValueError("current policy only")
        return self


class Hit(Data):
    id: UUID
    issue_id: UUID | None
    source: str
    category: str
    reference: str
    actor: UUID
    occurred: datetime
    state: str
    body: str
    version: int | None
    parent: UUID | None
    heading: str
    starts: datetime | None
    ends: datetime | None
    truncated: bool = False
    lexical: int | None = None
    semantic: int | None = None
    exact: int | None = None
    similarity: float | None = None
    score: float = 0
    trusted: Literal[False] = False
    active: bool | None = None


def hit(row: Any, limit: int = 600) -> Hit:
    body = safe(row["body"])
    fields = {k: row[k] for k in Hit.model_fields if k in row}
    fields.update(body=body[:limit], truncated=len(body) > limit)
    return Hit(**fields)


# Static SQL fragments only. Values including filters are bound by asyncpg.
_RECALL = """
SELECT id,issue_id,'message' AS source,message_type AS category,id::text AS reference,
actor_user_id AS actor,created_at AS occurred,'unverified' AS state,content AS body,
sequence_number AS version,NULL::uuid AS parent,'' AS heading,NULL::timestamptz AS starts,NULL::timestamptz AS ends
FROM issue_messages WHERE organization_id=:org AND issue_id=:issue
UNION ALL SELECT id,issue_id,'event',event_type,request_id::text,actor_user_id,created_at,'audit',
event_type,sequence_number,NULL,'',NULL,NULL FROM issue_events
WHERE organization_id=:org AND issue_id=:issue AND :audit
UNION ALL SELECT id,issue_id,'record',kind,coalesce(answer_id,evidence_id,id)::text,actor_id,created_at,state,
body,NULL,coalesce(answer_id,evidence_id),'',NULL,NULL FROM memory_records WHERE organization_id=:org AND issue_id=:issue
AND (:audit OR (kind=ANY(CAST(:shared_kinds AS text[])) AND (evidence_id IS NULL OR
    evidence_id IN (SELECT id FROM memory_evidence WHERE organization_id=:org AND issue_id=:issue
    AND source=ANY(CAST(:shared_sources AS text[]))))))
UNION ALL SELECT id,issue_id,'revision',operation,coalesce(record_id,conflict_id,id)::text,actor_id,created_at,'journal',
operation || ' ' || coalesce(reason,''),version,record_id,'',NULL,NULL FROM memory_revisions WHERE organization_id=:org AND issue_id=:issue
AND :audit
UNION ALL SELECT id,issue_id,'evidence',source,reference,actor_id,occurred,coalesce(outcome,'captured'),body,NULL,NULL,scope_note,NULL,NULL
FROM memory_evidence WHERE organization_id=:org AND issue_id=:issue
AND (:audit OR source=ANY(CAST(:shared_sources AS text[])))
"""
_ARCHIVE = """
SELECT c.id,d.issue_id,'chunk' AS source,d.category,d.key AS reference,d.actor_id AS actor,
d.created_at AS occurred,d.approval AS state,c.body,d.version,d.id AS parent,c.heading,d.starts,d.ends
FROM knowledge_chunks c JOIN knowledge_revisions d ON c.organization_id=d.organization_id AND c.document_id=d.id
WHERE d.organization_id=:org AND (d.issue_id IS NULL OR d.issue_id=:issue)
AND (:audit OR (d.candidate_id IS NULL AND d.origin <> 'reviewed_prd'))
"""


def corpus(u: Unit, q: Query) -> tuple[str, dict[str, Any]]:
    params: dict[str, Any] = dict(
        org=u.org,
        issue=u.issue,
        audit=u.access.allows(Permission.ISSUE_AUDIT_READ),
        shared_kinds=list(SHARED_KINDS),
        shared_sources=list(SHARED_SOURCES),
        history=q.history,
        instant=q.as_of or datetime.now(UTC),
        query=q.query,
        limit=q.limit,
        offset=q.offset,
    )
    streams = []
    if q.tier != "archive" and not q.policy:
        streams.append(_RECALL)
    if q.tier != "recall":
        streams.append(_ARCHIVE)
    where = ["TRUE"]
    for column, op, val in [
        ("source", "=", q.source),
        ("category", "=", "policy" if q.policy else q.category),
        ("state", "=", q.state),
        ("version", "=", q.version),
        ("occurred", ">=", q.after),
        ("occurred", "<", q.before),
    ]:
        if val is not None:
            key = "p" + str(len(where))
            params[key] = val
            where.append(f"{column}{op}:{key}")
    if q.approval:
        params["approval"] = q.approval.value
        where.append("source='chunk' AND state=:approval")
    if q.visibility:
        where.append(
            "issue_id IS NULL" if q.visibility == "organization" else "issue_id IS NOT NULL"
        )
    active = """CASE WHEN source='chunk' THEN state='approved' AND starts<=:instant AND (ends IS NULL OR ends>:instant)
        AND NOT EXISTS(SELECT FROM knowledge_revisions snapshot JOIN memory_records candidate ON candidate.organization_id=snapshot.organization_id AND candidate.issue_id=snapshot.issue_id AND candidate.id=snapshot.candidate_id WHERE snapshot.id=raw.parent AND snapshot.organization_id=:org AND candidate.state='disputed')
        AND NOT EXISTS(SELECT FROM knowledge_revisions n WHERE n.organization_id=:org AND n.key=raw.reference
        AND n.issue_id IS NOT DISTINCT FROM raw.issue_id AND n.version>raw.version AND n.approval IN ('approved','revoked')
        AND n.starts<=:instant) END"""
    where.append("(:history OR active IS NOT FALSE)")
    return (
        "WITH raw AS ("
        + " UNION ALL ".join(streams)
        + "), dated AS (SELECT *, "
        + active
        + " AS active FROM raw), corpus AS (SELECT *,encode(sha256(convert_to(body,'UTF8')),'hex') AS fingerprint FROM dated WHERE "
        + " AND ".join(where)
        + ") ",
        params,
    )


EXACT = """(id::text=:query OR parent::text=:query OR issue_id::text=:query OR reference=:query
OR category=:query OR state=:query OR heading=:query OR position(:query IN body)>0)"""


async def timeline(u: Unit, q: Query) -> list[Hit]:
    sql, p = corpus(u, q)
    if q.mode not in ("exact", "recent", "timeline"):
        raise Failure(422, "history_mode")
    condition = "WHERE " + EXACT if q.mode == "exact" else ""
    order = "ASC" if q.mode == "timeline" else "DESC"
    rows = await u.db.execute(
        text(
            sql
            + f"SELECT * FROM corpus {condition} ORDER BY occurred {order},(source='message') DESC,version {order},id LIMIT :limit OFFSET :offset"
        ),
        p,
    )
    return [hit(row, 10000 if q.mode == "exact" else 600) for row in rows.mappings()]
