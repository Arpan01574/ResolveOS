from datetime import UTC, datetime
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .analytics import Record, rows


class Preview(BaseModel, extra="forbid"):
    at: AwareDatetime


class Call(BaseModel, extra="forbid"):
    customer_id: UUID
    agent_id: UUID


def clock() -> datetime:
    return datetime.now(UTC)


def evaluate(policy: Record, instant: datetime) -> Record:
    local = instant.astimezone(ZoneInfo(policy["timezone"]))
    allowed = policy["opens"] <= local.time() < policy["closes"]
    return dict(
        policy_id=policy["id"],
        version=policy["version"],
        timezone=policy["timezone"],
        local_time=local.isoformat(),
        allowed=allowed,
        reason="ALLOW" if allowed else "OUTSIDE_HOURS",
    )


async def decision(db: AsyncConnection, instant: datetime) -> Record:
    policies = await rows(
        db,
        """SELECT * FROM policies WHERE approved AND code='OUTBOUND'
        AND effective_at<=:at ORDER BY effective_at DESC,version DESC LIMIT 1""",
        dict(at=instant),
    )
    if not policies:
        raise HTTPException(409, "No approved policy")
    return evaluate(policies[0], instant)


async def simulate(db: AsyncConnection, call: Call, instant: datetime) -> Record:
    if not await db.scalar(
        text("""SELECT true FROM customers c JOIN agents a ON a.id=c.assigned_agent_id
        WHERE c.id=:customer_id AND a.id=:agent_id AND a.is_active AND c.account_status='OPEN'"""),
        call.model_dump(),
    ):
        raise HTTPException(404, "Active assignment required")
    result = await decision(db, instant)
    call_id = uuid4()
    await db.execute(
        text("""INSERT INTO calls
        (id,customer_id,agent_id,attempted_at,status,duration_seconds,outcome,policy_id,policy_decision)
        VALUES (:id,:customer_id,:agent_id,:at,:status,0,:outcome,:policy,:reason)"""),
        call.model_dump()
        | dict(
            id=call_id,
            at=instant,
            status="COMPLETED" if result["allowed"] else "DENIED",
            outcome="NO_ANSWER" if result["allowed"] else "BLOCKED",
            policy=result["policy_id"],
            reason=result["reason"],
        ),
    )
    return result | {"call_id": call_id}
