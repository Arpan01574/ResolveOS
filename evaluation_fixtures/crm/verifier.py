"""Trusted black-box assertions. No candidate imports or source inspection."""

import asyncio
import json
import os
import sys
from uuid import UUID

import httpx

REGRESSION = ["catalog", "records", "filter", "policy", "productivity"]
COLLECTION = ["failed", "pending", "refunded"]
SUITES = {
    "crm_regression": REGRESSION,
    "collection_dashboard": REGRESSION + COLLECTION,
    "date_boundary": REGRESSION + ["midnight"],
    "candidate_verification": REGRESSION + COLLECTION + ["midnight"],
}


async def fetch(client, path, **kwargs):
    async with client.stream("POST" if "json" in kwargs else "GET", path, **kwargs) as response:
        assert response.status_code == 200
        UUID(response.headers["X-Request-ID"])
        data = bytearray()
        async for chunk in response.aiter_bytes(chunk_size=8192):
            data.extend(chunk)
            if len(data) > 131072:
                raise ValueError("Response over budget")
        return json.loads(data)


def day(n):
    return f"?start=2026-02-{n:02}&end=2026-02-{n + 1:02}"


async def check(client, name, observations):
    if name == "catalog":
        for table in ("agents", "customers"):
            (record,) = await fetch(client, table + "?limit=1")
            assert await fetch(client, table + "/" + record["id"]) == record
    elif name == "records":
        payments = await fetch(client, "payments" + day(2))
        assert len(payments) == 3
        assert sum(r["amount_minor"] for r in payments if r["status"] == "SETTLED") == 12000000
        assert {
            r["status"]: r["amount_minor"]
            for r in await fetch(client, "dashboard/payment-breakdown" + day(2))
        } == {"SETTLED": 12000000, "FAILED": 3000000}
    elif name == "filter":
        settled = await fetch(client, "payments" + day(2) + "&status=SETTLED")
        assert len(settled) == 2
        agent = settled[1]["agent_id"]
        report = await fetch(client, "dashboard/collections" + day(2) + "&agent_id=" + agent)
        assert report == {"currency": "INR", "count": 1, "amount_minor": 5000000}
    elif name == "policy":
        (policy,) = await fetch(client, "policies")
        assert (
            policy["approved"] and policy["timezone"] == "Asia/Kolkata" and policy["version"] == 1
        )
        for clock, allowed in [
            ("03:29", False),
            ("03:30", True),
            ("13:29", True),
            ("13:30", False),
            ("15:00", False),
        ]:
            result = await fetch(
                client, "dialer/eligibility", json={"at": f"2026-02-02T{clock}:00Z"}
            )
            assert result["allowed"] is allowed and result["policy_id"] == policy["id"]
    elif name == "productivity":
        metrics = await fetch(client, "productivity/summary?start=2026-01-01&end=2026-02-01")
        assert metrics["attempted"] == 600 and metrics["connected"] > 0
        assert metrics["total_activity_seconds"] == sum(metrics["activity_seconds"].values()) > 0
        assert (await fetch(client, "productivity/summary" + day(2)))["successful_collections"] == 2
    else:
        n, expected, count = {
            "failed": (2, 12000000, 2),
            "pending": (4, 23000, 1),
            "refunded": (5, 0, 0),
            "midnight": (8, 24000, 2),
        }[name]
        result = await fetch(client, "dashboard/collections" + day(n))
        # Only retain bounded, typed observations from a correlated HTTP 200.
        assert isinstance(result, dict) and set(result) == {"currency", "count", "amount_minor"}
        assert result["currency"] == "INR"
        for field in ("count", "amount_minor"):
            assert type(result[field]) is int and 0 <= result[field] < 2**63
        observations[name] = [result["amount_minor"], result["count"]]
        assert result == dict(currency="INR", count=count, amount_minor=expected)


async def verify(client, suite, *, observations=None):
    if observations is None:
        observations = {}
    results = {}
    for name in SUITES[suite]:
        try:
            await check(client, name, observations)
        except (AssertionError, ValueError, TypeError, IndexError, KeyError, httpx.HTTPError):
            results[name] = False
        else:
            results[name] = True
    return results


async def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    async with httpx.AsyncClient(
        base_url="http://candidate:8100/api/v1/",
        headers={"X-CRM-Key": os.environ["CRM_API_KEY"], "Accept-Encoding": "identity"},
        trust_env=False,
        timeout=4,
    ) as client:
        for _ in range(40):
            try:
                async with client.stream("GET", "http://candidate:8100/health/ready") as ready:
                    if ready.status_code == 200:
                        break
            except httpx.ConnectError:
                await asyncio.sleep(0.25)
                continue
            await asyncio.sleep(0.25)
        else:
            return 2
        observations = {}
        results = await verify(client, sys.argv[1], observations=observations)
        print("reports=" + json.dumps(observations), file=sys.stderr)
        print(json.dumps(results))
        return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
