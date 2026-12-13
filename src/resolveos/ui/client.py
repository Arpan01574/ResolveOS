"""Fixed-origin, JSON-only transport and short-lived process sessions."""

import asyncio
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass, field
from time import monotonic
from typing import Any
from uuid import UUID

import httpx
from pydantic import ValidationError

from resolveos.domain.schemas import Profile, Token

type Data = dict[str, Any]
COOKIE = "resolve_session"

ERRORS = {
    401: "Please sign in again.",
    403: "Your current role or disclosure does not permit this action.",
    404: "This record is unavailable in your workspace.",
    409: "The record changed or a prerequisite is missing. Refresh and review before deciding again.",
    422: "Check the required fields, length and sensitive content.",
    429: "Too many requests. Wait a moment and try again.",
    503: "The API is unavailable. Check readiness and refresh.",
}


class Problem(Exception):
    def __init__(self, status: int, reference: str = "", code: str = "") -> None:
        self.status = status
        self.code = code
        self.message = ERRORS.get(status, "The service could not complete this request.")
        if code == "uncertain":
            self.message = "No confirmation received. Refresh and check the record before retrying."
        elif code == "invalid_credentials":
            self.message = "Check your email and password."
        elif code in {
            "not_pending",
            "stale_review",
            "review_mismatch",
            "obsolete_approval",
            "stale_revision",
            "stale_approval",
            "stale_ticket",
            "invalid_transition",
            "business_disclosure_required",
            "reviewer_required",
            "sensitive_or_protected",
            "closure_blocked",
        }:
            self.message = code.replace("_", " ").capitalize() + ". " + self.message
        if re.fullmatch("[a-f0-9-]{36}", reference):
            self.message += " · Request " + reference[:8]
        super().__init__(self.message)


@dataclass(repr=False)
class Session:
    token: str = field(repr=False)
    expires: float
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32))


class Broker:
    def __init__(self, port: int = 8000, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.http = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{int(port)}",
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(15, connect=2),
            transport=transport,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=8),
        )
        self.secret = secrets.token_bytes(32)
        self.sessions: dict[str, Session] = {}

    def sign(self, value: str) -> str:
        return hmac.new(self.secret, value.encode(), hashlib.sha256).hexdigest()

    def current(self, key: str) -> Session | None:
        entry = self.sessions.get(key)
        if entry and entry.expires <= monotonic():
            self.sessions.pop(key, None)
            return None
        return entry

    async def login(self, email: str, password: str) -> tuple[str, int]:
        result = await self.request(
            None, "/api/v1/auth/login", dict(email=email, password=password)
        )
        try:
            t = Token.model_validate(result)
        except ValidationError:
            raise Problem(502) from None
        key = self.sign(secrets.token_urlsafe(40))
        for old in tuple(self.sessions):
            self.current(old)
        if len(self.sessions) >= 128:
            raise Problem(429)
        ttl = min(t.expires_in, 3600)
        self.sessions[key] = Session(t.access_token, monotonic() + ttl)
        try:
            await self.profile(key)
        except Problem:
            self.sessions.pop(key, None)
            raise
        return key, ttl

    async def profile(self, key: str) -> Profile:
        value = await self.request(key, "/api/v1/auth/me")
        try:
            return Profile.model_validate(value)
        except ValidationError:
            raise Problem(502) from None

    async def request(
        self, key: str | None, path: str, data: Data | None = None, params: Data | None = None
    ) -> Any:
        if not path.startswith(("/api/v1/", "/health/")) or ".." in path or "?" in path:
            raise ValueError("Invalid resource")
        headers = {}
        if key is not None:
            s = self.current(key)
            if not s:
                raise Problem(401)
            headers["Authorization"] = "Bearer " + s.token
        elif path != "/api/v1/auth/login":
            raise Problem(401)
        for attempt in range(2):
            try:
                response = await self.http.request(
                    "GET" if data is None else "POST",
                    path,
                    headers=headers,
                    json=data,
                    params=params,
                )
                if response.status_code == 401 and key:
                    self.sessions.pop(key, None)
                if key and not self.current(key):
                    raise Problem(401)
                result = response.json()
                if not response.is_success:
                    raise Problem(
                        response.status_code,
                        response.headers.get("x-request-id", ""),
                        str(result.get("error", "")) if isinstance(result, dict) else "",
                    )
                if not isinstance(result, (dict, list)):
                    raise Problem(502)
                return result
            except (httpx.HTTPError, ValueError):
                if data is not None:
                    raise Problem(503, code="uncertain") from None
                if attempt:
                    raise Problem(503) from None
                await asyncio.sleep(0.12)
        raise Problem(503)


@dataclass(repr=False)
class API:
    broker: Broker
    key: str
    profile: Profile
    org: UUID
    role: str
    directory: Data = field(default_factory=dict)

    @property
    def staff(self) -> bool:
        return self.role in {"ENGINEER", "ADMIN"}

    def name(self, ref: object) -> str:
        if not ref:
            return "Unassigned"
        if str(ref) == str(self.profile.id):
            return self.profile.full_name
        return next(
            (str(m["name"]) for m in self.directory["members"] if m["id"] == ref),
            "Member " + str(ref)[:5],
        )

    async def fetch(self, path: str, body: Data | None = None, **params: Any) -> Data:
        target = (
            path if path.startswith("/health/") else f"/api/v1/organizations/{self.org}/" + path
        )
        result = await self.broker.request(self.key, target, body, params)
        if isinstance(result, list) and all(isinstance(x, dict) for x in result):
            return {"items": result}
        if not isinstance(result, dict):
            raise Problem(502)
        return result

    async def optional(self, path: str, **params: Any) -> Data:
        try:
            return await self.fetch(path, **params)
        except Problem as exc:
            if exc.status not in {403, 404}:
                raise
            return {"restricted": True}
