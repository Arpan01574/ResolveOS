import hmac
import json
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import Annotated, Literal
from uuid import UUID, uuid4

from asyncpg import PostgresError  # type: ignore[import-untyped]
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.security import APIKeyHeader
from pydantic import AwareDatetime
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import JSONResponse

from . import analytics, dialer
from .analytics import Payments, Record, Window, rows
from .config import Runtime


async def connection(request: Request) -> AsyncIterator[AsyncConnection]:
    async with request.app.state.engine.begin() as db:
        yield db


DB = Annotated[AsyncConnection, Depends(connection, scope="function")]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100000)]
Range = Annotated[Window, Query()]


def create_app(config: Runtime | None = None) -> FastAPI:
    settings = config or Runtime()
    logs: deque[Record] = deque(maxlen=500)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = settings.engine()
        app.state.engine = engine
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(title="CollectCRM", version="1.0", lifespan=lifespan, redirect_slashes=False)

    @app.middleware("http")
    async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
        request.state.request_id = str(uuid4())
        start = perf_counter()
        category = None
        try:
            response = await call_next(request)
        except Exception as exc:
            category = type(exc).__name__
            status = 503 if isinstance(exc, (OSError, SQLAlchemyError, PostgresError)) else 500
            response = JSONResponse(
                {"error": "service_unavailable" if status == 503 else "internal_error"},
                status_code=status,
            )
        event = dict(
            timestamp=datetime.now(UTC).isoformat(),
            request_id=request.state.request_id,
            service="CollectCRM",
            level="ERROR"
            if response.status_code >= 500
            else "WARNING"
            if response.status_code >= 400
            else "INFO",
            operation=getattr(request.scope.get("route"), "path", "unknown"),
            status=response.status_code,
            duration_ms=round((perf_counter() - start) * 1000, 2),
            error=category,
            **getattr(request.state, "details", {}),
        )
        logs.append(event)
        print(json.dumps(event), flush=True)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> Response:
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    @app.get("/health/live")
    async def live() -> Record:
        return {"status": "live"}

    @app.get("/health/ready")
    async def ready(db: DB) -> Record:
        await db.execute(
            text("SELECT 1 FROM agents,customers,payments,policies,calls,activities LIMIT 0")
        )
        return {"status": "ready"}

    async def authorize(
        key: Annotated[str | None, Depends(APIKeyHeader(name="X-CRM-Key", auto_error=False))],
    ) -> None:
        if not key or not hmac.compare_digest(
            key.encode(), settings.api_key.get_secret_value().encode()
        ):
            raise HTTPException(401, "Invalid demo key")

    api = APIRouter(prefix="/api/v1", dependencies=[Depends(authorize)])

    @api.get("/diagnostics/logs")
    async def history(
        request_id: UUID | None = None,
        level: Literal["INFO", "WARNING", "ERROR"] | None = None,
        since: AwareDatetime | None = None,
        until: AwareDatetime | None = None,
        operation: str | None = None,
        limit: Limit = 25,
    ) -> list[Record]:
        return [
            r
            for r in reversed(logs)
            if (not request_id or r["request_id"] == str(request_id))
            and (not level or r["level"] == level)
            and (not operation or r["operation"] == operation)
            and (not since or datetime.fromisoformat(r["timestamp"]) >= since)
            and (not until or datetime.fromisoformat(r["timestamp"]) < until)
        ][:limit]

    def catalog(table: str) -> None:
        @api.get("/" + table, name="list_" + table)
        async def listing(db: DB, limit: Limit = 50, offset: Offset = 0) -> list[Record]:
            return await rows(
                db,
                f"SELECT * FROM {table} ORDER BY id LIMIT :limit OFFSET :offset",
                dict(limit=limit, offset=offset),
            )

    def detail(table: str) -> None:
        @api.get("/" + table + "/{record_id}", name="get_" + table)
        async def get(db: DB, record_id: UUID) -> Record:
            found = await rows(db, f"SELECT * FROM {table} WHERE id=:id", dict(id=record_id))
            if not found:
                raise HTTPException(404, "Unknown record")
            return found[0]

    for table in ("agents", "customers", "policies"):
        catalog(table)
        detail(table)
    detail("payments")

    @api.get("/payments")
    async def payments(request: Request, db: DB, q: Annotated[Payments, Query()]) -> list[Record]:
        request.state.details = dict(filters=q.model_dump(mode="json"))
        return await analytics.payments(db, q)

    @api.get("/dashboard/collections")
    async def collections(request: Request, db: DB, q: Range) -> Record:
        result = await analytics.collections(db, q)
        request.state.details = q.model_dump(mode="json") | result
        return result

    @api.get("/dashboard/payment-breakdown")
    async def breakdown(db: DB, q: Range) -> list[Record]:
        return await analytics.breakdown(db, q)

    @api.post("/dialer/eligibility")
    async def eligibility(request: Request, db: DB, preview: dialer.Preview) -> Record:
        result = await dialer.decision(db, preview.at)
        request.state.details = dict(
            decision=result["reason"], version=result["version"], local_time=result["local_time"]
        )
        return result

    @api.post("/dialer/calls", status_code=201)
    async def simulate(
        request: Request, db: DB, data: dialer.Call, now: Annotated[datetime, Depends(dialer.clock)]
    ) -> Record:
        result = await dialer.simulate(db, data, now)
        request.state.details = dict(
            decision=result["reason"], version=result["version"], local_time=result["local_time"]
        )
        return result

    @api.get("/productivity/summary")
    async def summary(db: DB, q: Range) -> Record:
        return await analytics.productivity(db, q)

    @api.get("/productivity/agents/{agent_id}")
    async def by_agent(db: DB, agent_id: UUID, q: Range) -> Record:
        if q.agent_id and q.agent_id != agent_id:
            raise HTTPException(422, "Agent mismatch")
        if not await db.scalar(text("SELECT true FROM agents WHERE id=:id"), dict(id=agent_id)):
            raise HTTPException(404, "Unknown agent")
        return await analytics.productivity(db, q.model_copy(update={"agent_id": agent_id}))

    app.include_router(api)
    return app
