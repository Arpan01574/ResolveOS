from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

ZONE = ZoneInfo("Asia/Kolkata")
type Record = dict[str, Any]
type Status = Literal["SETTLED", "FAILED", "PENDING", "REFUNDED"]


class Window(BaseModel, extra="forbid"):
    start: date = Field(date(2026, 1, 1), ge=date(2000, 1, 1))
    end: date = Field(date(2026, 3, 1), le=date(2100, 1, 1))
    agent_id: UUID | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start >= self.end or (self.end - self.start).days > 366:
            raise ValueError("Use a positive range of at most 366 days")
        return self

    def parameters(self) -> Record:
        return {
            "start": datetime.combine(self.start, time(), ZONE).astimezone(UTC),
            "end": datetime.combine(self.end, time(), ZONE).astimezone(UTC),
            "agent": self.agent_id,
        }


class Payments(Window):
    status: Status | None = None
    limit: int = Field(50, ge=1, le=100)
    offset: int = Field(0, ge=0, le=100000)


def period(column: str, *, summary: bool = False) -> str:
    upper = "<=" if summary else "<"
    return f"{column} >= :start AND {column} {upper} :end AND (CAST(:agent AS uuid) IS NULL OR agent_id=:agent)"


async def rows(db: AsyncConnection, query: str, params: Record) -> list[Record]:
    result = await db.execute(text(query), params)
    return [dict(r) for r in result.mappings()]


async def payments(db: AsyncConnection, q: Payments) -> list[Record]:
    return await rows(
        db,
        f"""SELECT * FROM payments WHERE {period("transaction_at")}
        AND (CAST(:status AS text) IS NULL OR status=:status)
        ORDER BY transaction_at,id LIMIT :limit OFFSET :offset""",
        q.parameters() | dict(status=q.status, limit=q.limit, offset=q.offset),
    )


async def breakdown(db: AsyncConnection, q: Window) -> list[Record]:
    return await rows(
        db,
        f"""SELECT status,count(*) AS count,sum(amount_minor)::bigint AS amount_minor
        FROM payments WHERE {period("transaction_at")} GROUP BY status ORDER BY status""",
        q.parameters(),
    )


async def collections(db: AsyncConnection, q: Window) -> Record:
    criteria = period("transaction_at", summary=True)
    return (
        await rows(
            db,
            f"""SELECT 'INR' AS currency, count(*) AS count,
        coalesce(sum(amount_minor),0)::bigint AS amount_minor FROM payments WHERE {criteria}""",
            q.parameters(),
        )
    )[0]


async def productivity(db: AsyncConnection, q: Window) -> Record:
    params = q.parameters()
    calls = (
        await rows(
            db,
            f"""SELECT count(*) AS attempted,
        count(*) FILTER (WHERE outcome='CONNECTED') AS connected,
        count(*) FILTER (WHERE status='DENIED') AS denied,
        coalesce(sum(duration_seconds) FILTER (WHERE outcome='CONNECTED'),0) AS seconds FROM calls WHERE {period("attempted_at")}""",
            params,
        )
    )[0]
    activities = await rows(
        db,
        f"""SELECT activity_type,sum(duration_seconds) AS seconds
        FROM activities WHERE {period("started_at")} GROUP BY activity_type ORDER BY activity_type""",
        params,
    )
    settled = await db.scalar(
        text(
            f"SELECT count(*) FROM payments WHERE {period('transaction_at')} AND status='SETTLED'"
        ),
        params,
    )
    return dict(
        **calls,
        average_connected_seconds=round(Decimal(calls["seconds"]) / calls["connected"], 2)
        if calls["connected"]
        else 0,
        activity_seconds={r["activity_type"]: r["seconds"] for r in activities},
        total_activity_seconds=sum(r["seconds"] for r in activities),
        successful_collections=settled,
    )
