"""Single Groq endpoint for all roles. Billing plan is an operator attestation."""

import asyncio
import sqlite3
from dataclasses import dataclass
from time import monotonic
from typing import Any

import httpx
from pydantic import SecretStr

from resolveos.core.errors import Failure
from resolveos.memory.contracts import safe

from .gateway import Capabilities, Reply, Request, compact_schema, validate
from .prompt import SYSTEM
from .routing import PRIMARY, ROUTINE, Options, Resolution, Task

MODEL = PRIMARY
LEGACY_MODELS = (MODEL, ROUTINE)
ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"


async def exchange(key: SecretStr, body: dict[str, Any], seconds: int) -> httpx.Response:
    """Transport boundary. No SDK retries, redirects, environment proxy or hosted tools."""
    if "tools" in body or "functions" in body:
        raise Failure(403, "hosted_tools_disabled")
    async with httpx.AsyncClient(
        trust_env=False, follow_redirects=False, timeout=seconds
    ) as client:
        return await client.post(
            ENDPOINT, json=body, headers={"Authorization": "Bearer " + key.get_secret_value()}
        )


def rejection(response: httpx.Response) -> Reply:
    """Use an allowlist. Error payloads can echo model output or caller input."""
    status = response.status_code
    if status == 400:
        details = response.json().get("error", {})
        code = details.get("code")
        if code in ("json_validate_failed", "tool_use_failed", "failed_generation"):
            return Reply(error=code, retryable=True)
        message = str(details.get("message", "")).lower()
        if "rate limit" in message:
            return Reply(error="rate_limit")
        if any(word in message for word in ("quota", "billing", "payment", "credit")):
            return Reply(error="billing")
        for fragment, category in (
            ("context length", "context_length"),
            ("too large", "request_too_large"),
            ("response_format", "response_format"),
            ("schema", "unsupported_schema"),
            ("tool", "unexpected_tool"),
            ("token", "token_parameter"),
            ("messages", "invalid_messages"),
            ("reasoning", "reasoning_parameter"),
        ):
            if fragment in message:
                return Reply(error=category)
    return Reply(
        error={
            400: "unsupported_request",
            401: "authentication",
            402: "billing",
            403: "permission_denied",
            429: "rate_limit",
        }.get(status, "provider_error")
    )


def wire_schema(request: Request) -> dict[str, Any]:
    """Inline the acyclic Pydantic schema and express literals as singleton enums."""
    schema = request.schema_for_provider()
    definitions = schema.pop("$defs")

    def expand(value: Any) -> Any:
        if isinstance(value, list):
            return [expand(item) for item in value]
        if not isinstance(value, dict):
            return value
        if "$ref" in value:
            if len(value) != 1 or not value["$ref"].startswith("#/$defs/"):
                raise ValueError("unsupported_reference")
            return expand(definitions[value["$ref"].split("/")[-1]])
        out = {k: expand(v) for k, v in value.items()}
        if "const" in out:
            out["enum"] = [out.pop("const")]
        return out

    return dict(expand(compact_schema(schema)))


def payload(request: Request) -> dict[str, Any]:
    return dict(
        model=request.model,
        messages=[
            dict(role="system", content=SYSTEM),
            dict(role="user", content=safe(request.inputs)),
        ],
        temperature=0,
        reasoning_effort="low",
        include_reasoning=False,
        max_completion_tokens=request.output,
        stream=False,
        response_format=dict(
            type="json_schema",
            json_schema=dict(name="decision", strict=True, schema=wire_schema(request)),
        ),
    )


@dataclass
class SessionBudget:
    """Single sequential evaluation, including smoke, errors and any corrections."""

    max_calls: int = 80
    max_tokens: int = 180000
    calls: int = 0
    charged: int = 0
    inputs: int = 0
    outputs: int = 0

    def reserve(self, req: Request) -> bool:
        ceiling = req.estimate + req.output
        if (
            self.calls >= min(self.max_calls, 80)
            or self.charged + ceiling > min(self.max_tokens, 180000)
            or req.model not in LEGACY_MODELS
            or not 1 <= req.output <= 1200
        ):
            return False
        self.calls += 1
        self.charged += ceiling
        return True

    def settle(self, req: Request, reply: Reply) -> None:
        if reply.inputs is None or reply.outputs is None:
            return
        self.inputs += reply.inputs
        self.outputs += reply.outputs
        self.charged += reply.inputs + reply.outputs - req.estimate - req.output


class GroqFree:
    """No SDK retries, untrusted redirects, paid fallback or implicit credentials."""

    capabilities = Capabilities()

    def __init__(
        self,
        key: SecretStr,
        *,
        confirmed_free: bool,
        live_enabled: bool,
        budget: SessionBudget,
        model: str = MODEL,
        options: Options | None = None,
    ) -> None:
        if not (confirmed_free and live_enabled and key.get_secret_value().startswith("gsk_")):
            raise ValueError("free_plan_confirmation_and_groq_key_required")
        if model not in LEGACY_MODELS:
            raise ValueError("unsupported_model")
        self.options = options or Options()
        self.model = model
        self._key = key
        self.budget = budget
        self.stopped = False
        self.last_status = 0
        self.dispatched = 0
        self.remaining: int | None = None
        self.last_time = 0.0
        self.latency_ms = 0.0
        self.wait_ms = 0.0
        self.returned_model: str | None = None
        self._lock = asyncio.Lock()

    async def generate(self, request: Request) -> Reply:
        async with self._lock:
            self.last_status = 0
            if self.stopped or request.model != self.model or not self.budget.reserve(request):
                self.stopped = True
                return Reply(error="evaluation_stopped")
            body = payload(request)
            if self.remaining is not None:
                # Smooth token-bucket traffic. The service remains authoritative.
                tpm = self.options.quota(self.model)[2]
                demand = min(tpm, request.estimate // 4 + request.output)
                pause = max(
                    0.0, (demand - self.remaining) * 60 / tpm - (monotonic() - self.last_time)
                )
                if pause:
                    wait_start = monotonic()
                    try:
                        await asyncio.sleep(pause)
                    except asyncio.CancelledError:
                        self.stopped = True
                        raise
                    finally:
                        self.wait_ms += (monotonic() - wait_start) * 1000
            # Preserve the original smoke API, but account through the same dispatcher.
            from .dispatch import Session
            from .quota import Blocked

            session = Session(
                self._key,
                self.options,
                request.resolution or Resolution(id=request.correlation),
                request.correlation,
            )
            try:
                task = Task.REASON if self.model == PRIMARY else Task.CLASSIFY
                decision = await session.one(
                    self.model,
                    task,
                    "compatibility_smoke",
                    body,
                    lambda value: validate(Reply(text=value)),
                    0,
                    False,
                )
                self.returned_model = self.model
                item = session.events[-1]
                reply = Reply(
                    text=decision.model_dump_json(),
                    inputs=item["inputs"],
                    outputs=item["outputs"],
                    reasoning=item["reasoning"],
                    invocations=session.events,
                )
                self.budget.settle(request, reply)
                return reply
            except (Failure, Blocked) as exc:
                self.stopped = True
                return Reply(error=exc.code, invocations=session.events)
            except (OSError, sqlite3.Error):
                self.stopped = True
                return Reply(error="accounting_unavailable")
            except asyncio.CancelledError:
                self.stopped = True
                raise
            finally:
                self.last_time = monotonic()
                if session.events:
                    self.dispatched += len(session.events)
                    self.last_status = session.events[-1]["status"]
                    self.latency_ms += session.events[-1]["ms"]
