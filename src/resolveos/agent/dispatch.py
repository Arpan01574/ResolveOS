"""Per-resolution dispatch through the common Groq transport. All costs are Free-plan estimates."""

import asyncio
import json
import random
import sqlite3
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from time import monotonic, time
from typing import Any
from uuid import UUID

import httpx
from pydantic import SecretStr, ValidationError

from resolveos.core.errors import Failure
from resolveos.memory.contracts import safe

from . import groq
from .quota import Blocked, Ledger, retry_after
from .routing import GUARD, MODELS, PRIMARY, ROUTINE, SAFETY, SECONDARY, Options, Resolution, Task


def encode(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=str
    )


def distinct_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate_review_field")
    return values


def estimate(body: dict[str, Any]) -> int:
    # A pacing estimate for text + schema, separate from the planner's byte ceiling.
    text = encode(body)
    ascii_count = sum(c.isascii() for c in text)
    return 128 + (ascii_count + 2) // 3 + len(text.encode()) - ascii_count


def message(
    model: str, task: Task, text: str, instructions: str, schema: dict[str, Any] | None, output: int
) -> dict[str, Any]:
    spec = MODELS[model]
    if task not in spec.tasks or task == Task.VISUAL or not text.strip() or not 1 <= output <= 1200:
        raise Failure(403, "unsupported_task")
    body: dict[str, Any] = dict(
        model=model,
        stream=False,
        max_completion_tokens=output,
        messages=[dict(role="user", content=safe(text))],
    )
    if model == GUARD:
        if instructions or schema or output != 16 or len(text.encode()) > 432:
            raise Failure(422, "guard_context")
        return body
    if not instructions or not schema:
        raise Failure(422, "schema_required")
    body["messages"].insert(0, dict(role="system", content=instructions))
    body.update(
        temperature=0,
        reasoning_effort=spec.effort,
        response_format=dict(
            type="json_schema",
            json_schema=dict(name="result", schema=schema, strict=spec.mode == "strict"),
        ),
    )
    if model in {PRIMARY, ROUTINE, SAFETY}:
        body["include_reasoning"] = False
    return body


_RETRY = {
    "timeout",
    "network",
    "provider_server",
    "rate_limit",
    "invalid_response",
    "invalid_decision",
    "ambiguous_classification",
    "truncated",
    "json_validate_failed",
    "tool_use_failed",
    "failed_generation",
    "unsupported_schema",
    "model_unavailable",
    "response_format",
}
_LOCAL = {
    "minute_exhausted",
    "daily_exhausted",
    "circuit_open",
    "provider_limit",
    "request_too_large",
}


@dataclass
class Session:
    key: SecretStr = field(repr=False)
    options: Options
    resolution: Resolution
    correlation: UUID
    events: list[dict[str, Any]] = field(default_factory=list)
    checks: dict[str, Any] = field(default_factory=dict)
    retry_wait: float = 0
    pace_until: float = 0
    authorize: Callable[[UUID, UUID], Awaitable[None]] | None = None
    organization: UUID | None = None
    context_window: int = 32000

    async def one[T](
        self,
        model: str,
        task: Task,
        route: str,
        body: dict[str, Any],
        parse: Callable[[str], T],
        attempt: int,
        fallback: bool,
    ) -> T:
        if model not in MODELS or task not in MODELS[model].tasks or body.get("model") != model:
            raise Failure(403, "model_mismatch")
        inp = 496 if model == GUARD else estimate(body)
        out = int(body["max_completion_tokens"])
        if inp + out > min(MODELS[model].window, self.context_window, self.options.quota(model)[2]):
            raise Blocked("request_too_large")
        if self.authorize:
            await self.authorize(self.resolution.id, self.correlation)
        ledger = Ledger(self.options)
        ticket = await asyncio.to_thread(
            ledger.reserve,
            self.resolution,
            self.correlation,
            model,
            task,
            route,
            inp,
            out,
            attempt,
            fallback,
        )
        started = monotonic()
        status = 0
        code = "cancelled"
        headers: Mapping[str, str] = {}
        inputs = outputs = reasoning = None
        self.retry_wait = 0
        try:
            async with asyncio.timeout(self.options.timeout):
                response = await groq.exchange(self.key, body, self.options.timeout)
            headers = response.headers
            status = response.status_code
            if status != 200:
                if "retry-after" in headers or status == 429:
                    self.retry_wait = retry_after(headers.get("retry-after", ""), time())
                if status >= 500:
                    raise Failure(503, "provider_server")
                if status == 404:
                    raise Failure(503, "model_unavailable")
                raise Failure(503, groq.rejection(response).error or "provider_error")
            data = response.json()
            if data["model"] != model:
                raise Failure(403, "model_mismatch")
            usage = data["usage"]
            counts = (usage["prompt_tokens"], usage["completion_tokens"])
            if any(type(n) is not int or n < 0 for n in counts) or not counts[0]:
                raise Failure(503, "unverified_usage")
            inputs, outputs = counts
            extra = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
            if extra is not None and (type(extra) is not int or not 0 <= extra <= outputs):
                raise Failure(503, "unverified_usage")
            reasoning = extra
            if outputs > out or inputs > inp or inputs + outputs > MODELS[model].window:
                raise Failure(503, "usage_exceeded")
            choice = data["choices"][0]
            answer = choice["message"]
            if (
                answer.get("refusal")
                or answer.get("tool_calls")
                or answer.get("function_call")
                or choice["finish_reason"] in ("content_filter", "tool_calls")
            ):
                raise Failure(403, "provider_refusal")
            if choice["finish_reason"] != "stop":
                raise Failure(422, "truncated")
            text = answer["content"]
            if not isinstance(text, str) or not 0 < len(text) <= 16000:
                raise Failure(422, "invalid_response")
            if task == Task.VERIFY:
                # Do not let last-key-wins decoding erase an adverse finding.
                json.loads(text, object_pairs_hook=distinct_keys)
            value = parse(text)
            code = "validated"
            return value
        except Failure as exc:
            code = exc.code
            raise
        except (TimeoutError, httpx.TimeoutException):
            code = "timeout"
            raise Failure(503, code) from None
        except httpx.HTTPError:
            code = "network"
            raise Failure(503, code) from None
        except (
            ValidationError,
            ValueError,
            IndexError,
            KeyError,
            AttributeError,
            TypeError,
            RecursionError,
        ):
            code = "invalid_response"
            raise Failure(422, code) from None
        finally:
            elapsed = round(1000 * (monotonic() - started), 2)
            left = await asyncio.shield(
                asyncio.to_thread(
                    ledger.finish,
                    ticket,
                    code,
                    status,
                    elapsed,
                    headers,
                    inputs,
                    outputs,
                    reasoning,
                )
            )
            self.events.append(
                dict(
                    id=ticket.id,
                    correlation=str(self.correlation),
                    resolution=str(self.resolution.id),
                    task=task.value,
                    model=model,
                    route=route,
                    response_format=body.get("response_format", {}).get("type"),
                    body_bytes=len(encode(body).encode()),
                    schema_bytes=len(encode(body["response_format"]).encode())
                    if "response_format" in body
                    else 0,
                    inputs=inputs,
                    outputs=outputs,
                    reasoning=reasoning,
                    total=inputs + outputs if inputs is not None and outputs is not None else None,
                    ms=elapsed,
                    usd=0,
                    attempt=attempt,
                    fallback=fallback,
                    outcome=code,
                    remaining=left,
                    reserved_input=inp,
                    reserved_output=out,
                    status=status,
                )
            )

    async def ask[T](
        self,
        task: Task,
        route: str,
        text: str,
        instructions: str,
        schema: dict[str, Any] | None,
        output: int,
        parse: Callable[[str], T],
    ) -> tuple[str, T]:
        targets = self.options.targets(task)
        attempts = 0
        previous = ""
        while True:
            fallback = attempts > 0 and len(targets) > 1
            model = targets[-1] if fallback else targets[0]
            if self.options.recovery_stop and model == SECONDARY and task != Task.VERIFY:
                raise Failure(429, previous or "independent_verifier_unavailable")
            body = message(model, task, text, instructions, schema, output)
            # Strict mode failed on negative evidence even with a flat schema.
            # In linked recovery use the proven object transport first, with the
            # same strict local parser. Never repeat an identical failed envelope.
            object_first = bool(self.options.recovery_stop and route == "evidence_required")
            if (
                task == Task.VERIFY
                and model == SECONDARY
                and bool(attempts) != object_first
                and schema
            ):
                # Only transport changes. Same reviewer, facts, local parser and rejection gates.
                body["response_format"] = {"type": "json_object"}
                body["messages"][0]["content"] += (
                    "\nReturn one JSON object matching this contract: " + encode(schema)
                )
            try:
                value = await self.one(
                    model, task, previous or route, body, parse, attempts, fallback
                )
                return model, value
            except Blocked as exc:
                # No ticket was issued. A bounded wait can preserve the primary
                # role without spending a retry or bypassing a rolling limit.
                if (
                    exc.code in {"minute_exhausted", "provider_limit"}
                    and 0 < exc.delay <= 60
                    and self.checks.get("quota_wait_ms", 0) + (exc.delay + 0.1) * 1000
                    <= self.options.quota_wait_seconds * 1000
                    and monotonic() + exc.delay + 0.1 < self.pace_until
                ):
                    await asyncio.sleep(exc.delay + 0.1)
                    self.checks["quota_wait_ms"] = self.checks.get("quota_wait_ms", 0) + round(
                        1000 * (exc.delay + 0.1)
                    )
                    continue
                if (
                    self.pace_until
                    and exc.code in {"minute_exhausted", "provider_limit"}
                    and exc.delay > 0
                ):
                    # Never spend a retry on a different role to outrun a rolling deadline.
                    self.checks["quota_delay_ms"] = round(exc.delay * 1000)
                    raise Failure(429, "quota_wait_exhausted") from None
                if exc.code not in _LOCAL or attempts or len(targets) == 1:
                    raise Failure(429, exc.code) from None
                previous = exc.code
            except Failure as exc:
                if (
                    exc.code not in _RETRY
                    or attempts >= min(self.options.retries, self.resolution.retries)
                    or task in (Task.SAFETY, Task.SCREEN)
                    or (
                        task == Task.VERIFY
                        and (
                            attempts >= 1
                            or exc.code
                            not in {
                                "json_validate_failed",
                                "truncated",
                                "invalid_response",
                                "unsupported_schema",
                                "response_format",
                            }
                        )
                    )
                    or self.retry_wait > 3
                ):
                    raise
                previous = exc.code
                await asyncio.sleep(
                    max(self.retry_wait, 0.25 * 2**attempts + random.uniform(0, 0.15))
                )
            except (OSError, sqlite3.Error):
                raise Failure(503, "accounting_unavailable") from None
            attempts += 1
            if attempts > min(self.options.retries, self.resolution.retries):
                raise Failure(429, previous)
