"""Offline checks for the explicitly injected synthetic-case provider."""

import asyncio
import json
from decimal import Decimal
from time import monotonic
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from evaluation_fixtures.agent.fixture import call
from resolveos.agent.contracts import Limits, Spend
from resolveos.agent.gateway import Config, Request, invoke, validate
from resolveos.agent.groq import ENDPOINT, MODEL, GroqFree, SessionBudget, payload, rejection
from resolveos.core.errors import Failure
from resolveos.memory.contracts import safe


@pytest.fixture(autouse=True)
def isolated_ledger(tmp_path, monkeypatch):
    # Transport doubles must never debit a developer's real organization ledger.
    monkeypatch.chdir(tmp_path)


def request():
    return Request(model=MODEL, inputs="{}", output=320, timeout=5, correlation=uuid4())


def provider(**kw):
    return GroqFree(
        SecretStr("gsk_" + "synthetic" * 3),
        confirmed_free=True,
        live_enabled=True,
        budget=SessionBudget(**kw),
    )


def test_free_credential_isolation():
    key = SecretStr("gsk_" + "synthetic" * 3)
    with pytest.raises(Failure):
        safe(key.get_secret_value())
    for free, live in [(False, False), (True, False), (False, True)]:
        with pytest.raises(ValueError):
            GroqFree(key, confirmed_free=free, live_enabled=live, budget=SessionBudget())
    cfg = Config(
        _env_file=None,
        provider="groq_free",
        model=MODEL,
        organization=uuid4(),
        live_eval_enabled=True,
    )
    with pytest.raises(Failure):
        cfg.require(cfg.organization)
    assert cfg.price(100, 25) == Decimal(0)
    assert not Spend().reserve(Limits(usd=0), 1, 1, Decimal("0.000001"))
    assert not Spend().reserve(Limits(usd=0), 1, 1, None)


def test_budget_preflight():
    req = request()
    budget = SessionBudget(max_calls=2, max_tokens=req.estimate + req.output)
    assert not budget.reserve(req.model_copy(update={"model": "other"}))
    assert budget.reserve(req)
    assert not budget.reserve(req)
    assert budget.calls == 1 and budget.charged == req.estimate + req.output


def test_wire_schema():
    body = payload(request())
    response = body["response_format"]["json_schema"]
    assert response["strict"] and body["include_reasoning"] is False and "tools" not in body
    schema = response["schema"]
    choices = schema["properties"]["action"]["anyOf"]
    assert "$ref" not in json.dumps(schema)
    for item in [schema, *choices]:
        if item["type"] != "object":
            continue
        assert item["additionalProperties"] is False
        assert set(item["properties"]) == set(item["required"])
    assert choices[0]["properties"]["kind"]["enum"] == ["CALL_TOOL"]
    assert choices[0]["properties"]["tool"]["pattern"]


@pytest.mark.parametrize(
    "status,code",
    [(401, "authentication"), (402, "billing"), (429, "rate_limit"), (400, "unsupported_request")],
)
def test_redacted_error(status, code):
    response = httpx.Response(
        status, json={"error": {"message": "private-canary", "code": "private-canary"}}
    )
    result = rejection(response)
    assert result.error == code and "private-canary" not in repr(result)


async def test_count_actual_usage(monkeypatch):
    p = provider(max_calls=1)
    sent = []

    async def post(self, url, **kw):
        sent.append(url)
        assert "synthetic" not in str(kw["json"])
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps(call("issue"))}}
                ],
                "usage": {
                    "prompt_tokens": 119,
                    "completion_tokens": 50,
                    "completion_tokens_details": {"reasoning_tokens": 19},
                },
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = await invoke(p, request(), 32000)
    assert validate(response).action.tool == "issue"
    assert (response.inputs, response.outputs, response.reasoning) == (119, 50, 19)
    assert p.budget.charged == 169
    assert (await invoke(p, request(), 32000)).error == "evaluation_stopped"
    assert sent == [ENDPOINT]
    assert p.dispatched == 1 and p.last_status == 0


async def test_cancelled_pacing_holds_reservation_without_dispatch(monkeypatch):
    async def cancel(delay):
        raise asyncio.CancelledError

    p = provider()
    p.remaining = 0
    p.last_time = monotonic()
    monkeypatch.setattr(asyncio, "sleep", cancel)
    req = request()
    with pytest.raises(asyncio.CancelledError):
        await p.generate(req)
    assert p.stopped and not p.dispatched and p.budget.calls == 1
    assert p.budget.charged == req.estimate + req.output


@pytest.mark.parametrize("status", [402, 429])
async def test_access_stop_cannot_retry(monkeypatch, status):
    async def post(*args, **kwargs):
        return httpx.Response(status)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    p = provider()
    req = request()
    reply = await p.generate(req)
    assert p.stopped and not reply.retryable
    assert (await p.generate(req)).error == "evaluation_stopped"
    assert p.dispatched == p.budget.calls == 1
    assert p.budget.charged == req.estimate + req.output


async def test_fail_closed_usage(monkeypatch):
    async def post(*args, **kw):
        return httpx.Response(
            200, json={"model": MODEL, "choices": [{"finish_reason": "stop"}], "usage": {}}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    p = provider()
    reply = await invoke(p, request(), 32000)
    assert reply.error and p.stopped and p.budget.charged > 0
    await invoke(p, request(), 32000)
    assert p.budget.calls == 1


def test_scoped_citation_schema():
    a = uuid4()
    for refs in [(), (a,)]:
        req = request().model_copy(update={"citations": refs})
        schema = payload(req)["response_format"]["json_schema"]["schema"]
        constraint = schema["properties"]["evidence"]
        if refs:
            assert constraint["items"]["enum"] == [str(a)]
        else:
            assert constraint["maxItems"] == 0
    # No schema mutation across requests.
    assert "enum" not in request().schema_for_provider()["$defs"]["RefList"]["items"]


def test_validation_failure_has_no_provider_content():
    response = httpx.Response(
        400, json={"error": {"code": "json_validate_failed", "failed_generation": "private-canary"}}
    )
    error = rejection(response)
    assert error.retryable and "private-canary" not in repr(error)
