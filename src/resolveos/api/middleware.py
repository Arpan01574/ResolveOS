import asyncio
from collections import OrderedDict
from time import perf_counter
from uuid import UUID, uuid4

from asyncpg import PostgresError  # type: ignore[import-untyped]  # asyncpg ships no py.typed
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import JSONResponse

from resolveos.core.admission import Gate
from resolveos.core.errors import Failure
from resolveos.core.errors import category as error_category
from resolveos.core.logging import configure, correlation, record


def install(app: FastAPI, level: str) -> None:
    logger = configure(level)
    totals: OrderedDict[UUID, dict[str, int]] = OrderedDict()
    app.state.http_metrics = totals
    settings = app.state.settings
    requests = Gate(settings.http_concurrency)
    app.state.hashes = Gate(settings.login_concurrency)

    async def receive(request: Request) -> None:
        lengths = request.headers.getlist("content-length")
        if lengths and (
            len(lengths) != 1
            or not lengths[0].isascii()
            or not lengths[0].isdigit()
            or len(lengths[0]) > 10
            or "transfer-encoding" in request.headers
        ):
            raise Failure(400, "invalid_length")
        limit = settings.request_bytes
        if lengths and int(lengths[0]) > limit:
            raise Failure(413, "request_too_large")
        body = bytearray()
        try:
            async with asyncio.timeout(settings.read_seconds):
                async for part in request.stream():
                    if len(body) + len(part) > limit:
                        raise Failure(413, "request_too_large")
                    body.extend(part)
        except TimeoutError:
            raise Failure(408, "request_timeout") from None
        if lengths and int(lengths[0]) != len(body):
            raise Failure(400, "invalid_length")
        # BaseHTTPMiddleware replays the cached bytes to the downstream JSON parser.
        request._body = bytes(body)

    def error(request: Request, status: int, code: str) -> JSONResponse:
        request.state.failure = code
        return JSONResponse(
            {"error": code, "request_id": str(request.state.request_id)},
            status_code=status,
            headers={"WWW-Authenticate": "Bearer"} if status == 401 else {},
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> Response:
        return error(request, 422, "invalid_request")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        return error(
            request, exc.status_code, "not_found" if exc.status_code == 404 else "http_error"
        )

    @app.exception_handler(Failure)
    async def domain_error(request: Request, exc: Failure) -> Response:
        return error(request, exc.status, exc.code)

    @app.middleware("http")
    async def handle(request: Request, call_next: RequestResponseEndpoint) -> Response:
        start = perf_counter()
        request.state.request_id = uuid4()
        category = None
        token = correlation.set(str(request.state.request_id))
        try:
            with requests.enter():
                await receive(request)
                response = await call_next(request)
        except Failure as exc:
            response = error(request, exc.status, exc.code)
        except Exception as exc:
            # Last boundary before the ASGI server. Never log exception text or SQL.
            category = type(exc).__name__
            if isinstance(exc, IntegrityError):
                response = error(request, 409, "conflict")
            elif isinstance(exc, (SQLAlchemyError, PostgresError, OSError)):
                response = error(request, 503, "database_unavailable")
            else:
                response = error(request, 500, "internal_error")
        finally:
            correlation.reset(token)
        failure = getattr(request.state, "failure", None)
        if failure:
            response.headers["X-Error-Category"] = error_category(failure, response.status_code)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        rid = str(request.state.request_id)
        response.headers["X-Request-ID"] = rid
        response.headers["Cache-Control"] = "no-store"
        org = getattr(request.state, "authorized_org", None)
        duration = round((perf_counter() - start) * 1000, 2)
        if org:
            bucket = totals.setdefault(
                org, dict(requests=0, errors=0, denied=0, database_errors=0, duration_ms=0)
            )
            totals.move_to_end(org)
            if len(totals) > 128:
                totals.popitem(last=False)
            bucket["requests"] += 1
            bucket["errors"] += int(response.status_code >= 400)
            bucket["denied"] += int(response.status_code == 403)
            bucket["database_errors"] += int(failure == "database_unavailable")
            bucket["duration_ms"] += round(duration)
        record(
            logger,
            response.status_code,
            request_id=rid,
            error=failure,
            operation="http",
            method=request.method
            if request.method in {"GET", "POST", "HEAD", "OPTIONS", "PUT", "PATCH", "DELETE"}
            else "OTHER",
            route=getattr(request.scope.get("route"), "path", "unmatched"),
            duration_ms=duration,
            exception=category,
        )
        return response
