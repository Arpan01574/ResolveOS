"""Read-only named database reports or bounded requests to the local demo."""

import argparse
import asyncio
import json
from datetime import date, datetime
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import text

from .collection_crm.analytics import Window
from .collection_crm.config import Diagnostic, Runtime

BASE = "http://127.0.0.1:8100/api/v1/"
ROUTES = {
    "dashboard": "dashboard/collections",
    "payments": "payments",
    "breakdown": "dashboard/payment-breakdown",
    "eligibility": "dialer/eligibility",
    "policies": "policies",
    "logs": "diagnostics/logs",
    "productivity": "productivity/summary",
}


async def audit(settings: Diagnostic, window: Window) -> list[dict[str, Any]]:
    engine = settings.engine()
    try:
        async with engine.begin() as db:
            await db.execute(text("SET TRANSACTION READ ONLY"))
            result = await db.execute(
                text("""SELECT status,count(*) AS transactions,sum(amount_minor)::bigint AS total_minor
                 FROM payments WHERE transaction_at >= :start AND transaction_at < :end
                 AND (CAST(:agent AS uuid) IS NULL OR agent_id=:agent) GROUP BY status ORDER BY status LIMIT 4"""),
                window.parameters(),
            )
            return [dict(r) for r in result.mappings()]
    finally:
        await engine.dispose()


async def request(operation: str, params: dict[str, Any]) -> dict[str, Any]:
    post = operation == "eligibility"
    async with httpx.AsyncClient(timeout=4, trust_env=False, follow_redirects=False) as client:
        async with client.stream(
            "POST" if post else "GET",
            BASE + ROUTES[operation],
            headers={
                "X-CRM-Key": Runtime().api_key.get_secret_value(),
                "Accept-Encoding": "identity",
            },
            params=None if post else params,
            json=params if post else None,
        ) as response:
            data = bytearray()
            async for chunk in response.aiter_raw(chunk_size=8192):
                data.extend(chunk)
                if len(data) > 65536:
                    raise ValueError("Response exceeds diagnostic limit")
            return dict(
                status=response.status_code,
                request_id=response.headers.get("x-request-id"),
                data=json.loads(data),
            )


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=[*ROUTES, "audit"])
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--agent-id", type=UUID)
    parser.add_argument("--request-id", type=UUID)
    parser.add_argument("--at", type=datetime.fromisoformat)
    parser.add_argument("--since", type=datetime.fromisoformat)
    parser.add_argument("--until", type=datetime.fromisoformat)
    parser.add_argument("--level", choices=["INFO", "WARNING", "ERROR"])
    args = vars(parser.parse_args())
    operation = args.pop("operation")
    params = {k: str(v) for k, v in args.items() if v is not None}
    async with asyncio.timeout(8):
        if operation == "audit":
            print(json.dumps(await audit(Diagnostic(), Window.model_validate(params))))
        else:
            print(json.dumps(await request(operation, params)))


if __name__ == "__main__":
    asyncio.run(main())
