from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from resolveos.agent.contracts import Call, Limits, Spend
from resolveos.agent.gateway import Config, Reply, Request, invoke, normalize, validate
from resolveos.agent.tools import Empty, register, route
from resolveos.core.errors import Failure


def test_configuration():
    org = uuid4()
    with pytest.raises(Failure):
        Config(_env_file=None).require(org)
    with pytest.raises(ValidationError):
        Config(_env_file=None, provider="script")
    settings = Config(
        _env_file=None,
        model="fixture",
        api_key="privatevalue",
        organization=org,
        provider="openai",
        input_usd_per_million=1,
        output_usd_per_million=3,
        max_cost_per_run_usd=1,
    )
    settings.require(org)
    assert "privatevalue" not in repr(settings)
    with pytest.raises(Failure):
        settings.require(org, live=True)
    with pytest.raises(Failure):
        settings.require(uuid4())
    assert settings.price(1, 1) == Decimal("0.000004")


def test_cost_reservation():
    limits = Limits(usd=Decimal("0.01"))
    assert not Spend().reserve(limits, 100, 20, None)
    first = Spend().reserve(limits, 100, 20, Decimal("0.006"))
    assert first.calls == 1 and not first.reserve(limits, 100, 20, Decimal("0.006"))


@pytest.mark.parametrize("value", ["{}", "null", '{"action":{"kind":"EXECUTE"}}', "invalid"])
def test_invalid(value):
    with pytest.raises(Failure):
        validate(Reply(text=value))


def test_refusal_and_usage():
    res = SimpleNamespace(
        status="completed",
        id="r1",
        usage=None,
        output_text="{}",
        output=[SimpleNamespace(content=[SimpleNamespace(type="refusal")])],
    )
    assert normalize(res).error == "refused" and normalize(res).inputs is None
    res.output = []
    res.status = "incomplete"
    res.usage = SimpleNamespace(
        input_tokens=10, output_tokens=2, input_tokens_details=None, output_tokens_details=None
    )
    assert normalize(res).outputs == 2 and normalize(res).error == "truncated"


async def test_overflow_timeout():
    class Slow:
        async def generate(self, req):
            raise TimeoutError

    req = Request(correlation=uuid4(), model="fixture", inputs="hello", timeout=1, output=30)
    assert (await invoke(Slow(), req, 1)).error == "context_overflow"
    assert (await invoke(Slow(), req, 64000)).retryable


def test_registry():
    with pytest.raises(ValueError):
        register("issue", "x", Empty, "issue", "issue")
    with pytest.raises(ValidationError):
        Call(kind="CALL_TOOL", tool="issue", arguments="{}", expected="x", actor="admin")


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (str(uuid4()), "exact"),
        ("read_file", "lexical"),
        ("where can we find records", "semantic"),
        ("unable to open CRM module", "hybrid"),
    ],
)
def test_router(query, expected):
    assert route(query) == expected


@pytest.mark.parametrize(
    "status,expected,retry",
    [
        (429, "rate_limit", True),
        (401, "authentication", False),
        (500, "provider_server", True),
        (400, "unsupported_request", False),
    ],
)
async def test_sdk_transport(monkeypatch, status, expected, retry):
    import httpx
    import openai
    from openai.resources.responses import AsyncResponses

    from resolveos.agent.gateway import OpenAI

    org = uuid4()
    cfg = Config(
        _env_file=None,
        model="fixture",
        api_key="privatevalue",
        organization=org,
        provider="openai",
        input_usd_per_million=1,
        output_usd_per_million=2,
        max_cost_per_run_usd=1,
    )

    async def create(self, **kw):
        fmt = kw["text"]["format"]
        assert fmt["strict"] and fmt["schema"]["additionalProperties"] is False and not kw["store"]
        assert "privatevalue" not in repr(kw)
        response = httpx.Response(status, request=httpx.Request("POST", "https://invalid.invalid"))
        raise openai.APIStatusError("privatevalue", response=response, body=None)

    monkeypatch.setattr(AsyncResponses, "create", create)
    req = Request(correlation=uuid4(), model="fixture", inputs="{}", timeout=1, output=250)
    result = await invoke(OpenAI(cfg), req, 64000)
    assert (result.error, result.retryable) == (expected, retry)
    assert "privatevalue" not in repr(result)


def test_invalid_observation():
    from resolveos.agent.diagnostics import check

    for name, data in [
        ("eligibility", {"allowed": "yes"}),
        ("dashboard", {"currency": "INR", "count": True, "amount_minor": 0}),
        ("logs", [{"request_id": "invalid"}]),
    ]:
        with pytest.raises(Failure, match="invalid_response"):
            check(name, data, {"request_id": str(uuid4())})
