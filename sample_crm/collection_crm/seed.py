"""Stable scenario records and a separate month of synthetic background activity."""

import random
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, Field
from sqlalchemy import text

from .config import Owner


class Counts(BaseModel):
    seed: int = 42
    agents: int = Field(12, ge=2, le=100)
    customers: int = Field(240, ge=2, le=2000)
    payments: int = Field(1500, ge=0, le=10000)
    calls: int = Field(600, ge=0, le=5000)
    activities: int = Field(1500, ge=0, le=10000)


def key(group: str, n: int) -> UUID:
    return uuid5(NAMESPACE_URL, f"collectcrm/{group}/{n}")


type Rows = list[dict[str, Any]]


def scenario() -> Rows:
    cases = [
        ("2026-02-02T10:00", 0, "SETTLED", 7000000),
        ("2026-02-02T15:00", 1, "SETTLED", 5000000),
        ("2026-02-02T16:00", 0, "FAILED", 3000000),
        ("2026-02-04T12:00", 0, "SETTLED", 23000),
        ("2026-02-04T13:00", 1, "PENDING", 7000),
        ("2026-02-05T12:00", 0, "REFUNDED", 16000),
        ("2026-02-08T00:00", 0, "SETTLED", 11000),
        ("2026-02-08T23:59:59.999999", 1, "SETTLED", 13000),
        ("2026-02-09T00:00", 1, "SETTLED", 17000),
    ]
    return [
        dict(
            id=key("example", n),
            transaction_reference=f"S-{n}",
            customer_id=key("customer", a),
            agent_id=key("agent", a),
            amount_minor=amount,
            currency="INR",
            status=status,
            transaction_at=datetime.fromisoformat(stamp + "+05:30"),
        )
        for n, (stamp, a, status, amount) in enumerate(cases)
    ]


def generate(c: Counts) -> dict[str, Rows]:
    rng = random.Random(c.seed)
    first = datetime(2026, 1, 1, 4, tzinfo=UTC)

    def instant() -> datetime:
        return first + timedelta(days=rng.randrange(28), seconds=rng.randrange(9 * 3600))

    agents = [
        dict(
            id=key("agent", i),
            employee_code=f"A{i:03}",
            name=f"Agent {i:03}",
            team=("East", "West")[i % 2],
            is_active=True,
        )
        for i in range(c.agents)
    ]
    customers = [
        dict(
            id=key("customer", i),
            customer_code=f"C{i:04}",
            display_name=f"Demo account {i:04}",
            assigned_agent_id=agents[i % c.agents]["id"],
            account_status="OPEN",
            outstanding_amount_minor=rng.randint(1, 5000) * 100,
        )
        for i in range(c.customers)
    ]
    policy = key("policy", 1)
    policies = [
        dict(
            id=policy,
            code="OUTBOUND",
            version=1,
            effective_at=datetime(2025, 1, 1, tzinfo=UTC),
            authority="Demo Operations Council",
            description="Local outbound call window",
            approved=True,
            timezone="Asia/Kolkata",
            opens=time(9),
            closes=time(19),
        )
    ]
    payments = scenario()
    for i in range(c.payments):
        customer = rng.choice(customers)
        payments.append(
            dict(
                id=key("payment", i),
                transaction_reference=f"P-{i:05}",
                customer_id=customer["id"],
                agent_id=customer["assigned_agent_id"],
                amount_minor=rng.randint(100, 800000),
                currency="INR",
                status=rng.choices(["SETTLED", "FAILED", "PENDING", "REFUNDED"], [76, 12, 8, 4])[0],
                transaction_at=instant(),
            )
        )
    calls = []
    for i in range(c.calls):
        customer = rng.choice(customers)
        connected = rng.random() < 0.72
        calls.append(
            dict(
                id=key("call", i),
                customer_id=customer["id"],
                agent_id=customer["assigned_agent_id"],
                attempted_at=instant(),
                status="COMPLETED",
                outcome="CONNECTED" if connected else "NO_ANSWER",
                duration_seconds=rng.randint(30, 420) if connected else 0,
                policy_id=policy,
                policy_decision="ALLOW",
            )
        )
    activities = []
    for i in range(c.activities):
        customer = rng.choice(customers)
        kind, seconds = rng.choice(
            [
                ("CUSTOMER_CALL", 240),
                ("CALL_SUMMARY", 150),
                ("MANUAL_DATA_ENTRY", 180),
                ("CUSTOMER_SEARCH", 70),
                ("REPORT_PREPARATION", 480),
            ]
        )
        activities.append(
            dict(
                id=key("activity", i),
                agent_id=customer["assigned_agent_id"],
                related_customer_id=customer["id"],
                activity_type=kind,
                started_at=instant(),
                duration_seconds=rng.randint(10, seconds),
            )
        )
    return dict(
        agents=agents,
        customers=customers,
        policies=policies,
        payments=payments,
        calls=calls,
        activities=activities,
    )


async def seed(settings: Owner, counts: Counts) -> None:
    engine = settings.engine()
    try:
        async with engine.begin() as db:
            for table, rows in generate(counts).items():
                if not rows:
                    continue
                columns = list(rows[0])
                sql = f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(':' + name for name in columns)}) ON CONFLICT (id) DO NOTHING"
                await db.execute(text(sql), rows)
    finally:
        await engine.dispose()
