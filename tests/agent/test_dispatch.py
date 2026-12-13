import asyncio
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from resolveos.agent import groq
from resolveos.agent.dispatch import Session
from resolveos.agent.quota import Ledger
from resolveos.agent.routing import PRIMARY, ROUTINE, SECONDARY, Options, Resolution, Task
from resolveos.core.errors import Failure


def session(tmp_path, **kw):
    return Session(
        SecretStr("synthetic"),
        Options(ledger=tmp_path / "quota", **kw),
        Resolution(id=uuid4()),
        uuid4(),
    )


def ok(model, text='{"result":"ok"}'):
    return httpx.Response(
        200,
        json={
            "model": model,
            "usage": {
                "prompt_tokens": 11,
                "completion_tokens": 5,
                "completion_tokens_details": {"reasoning_tokens": 3},
            },
            "choices": [{"finish_reason": "stop", "message": {"content": text}}],
        },
    )


@pytest.mark.parametrize("status", [429, 503, 404, 408])
async def test_retry_or_degrade(tmp_path, monkeypatch, status):
    s = session(tmp_path)

    async def provider(key, body, seconds):
        if body["model"] == PRIMARY:
            if status == 408:
                raise httpx.ReadTimeout("redacted")
            return httpx.Response(status, headers={"Retry-After": "0"})
        return ok(body["model"])

    monkeypatch.setattr(groq, "exchange", provider)
    assert await s.ask(Task.REASON, "test", "text", "system", {"type": "object"}, 32, str) == (
        SECONDARY,
        '{"result":"ok"}',
    )
    assert len(s.events) == 2 and s.events[1]["fallback"]
    assert s.events[1]["total"] == 16
    assert Ledger(s.options).history(s.resolution.id)[1]["reasoning"] == 3


@pytest.mark.parametrize("text", ["ok", '{"allow":false,"allow":true}'])
async def test_transport_rejects_invalid_or_ambiguous_json(tmp_path, monkeypatch, text):
    s = session(tmp_path)

    async def provider(key, body, seconds):
        return ok(body["model"], text)

    monkeypatch.setattr(groq, "exchange", provider)
    with pytest.raises(Failure, match="invalid_response"):
        await s.ask(Task.REASON, "test", "text", "system", {"type": "object"}, 32, str)
    assert all(e["outcome"] == "invalid_response" for e in s.events)
    assert s.events


@pytest.mark.parametrize("status", [401, 402, 403])
async def test_no_auth_fallback(tmp_path, monkeypatch, status):
    s = session(tmp_path)

    async def provider(*args):
        return httpx.Response(status)

    monkeypatch.setattr(groq, "exchange", provider)
    with pytest.raises(Failure):
        await s.ask(Task.CLASSIFY, "test", "text", "system", {"type": "object"}, 32, str)
    assert [e["model"] for e in s.events] == [ROUTINE]


async def test_cancellation(tmp_path, monkeypatch):
    s = session(tmp_path)

    async def provider(*args):
        raise asyncio.CancelledError

    monkeypatch.setattr(groq, "exchange", provider)
    with pytest.raises(asyncio.CancelledError):
        await s.ask(Task.REASON, "test", "text", "system", {"type": "object"}, 32, str)
    event = Ledger(s.options).history(s.resolution.id)[0]
    assert event["outcome"] == "cancelled" and event["tokens"] > 32
