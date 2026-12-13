"""ResolveCore configuration, decision validation and provider-neutral invocation."""

import asyncio
import json
import re
import unicodedata
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

import httpx
import openai
from pydantic import Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from resolveos.core.errors import Failure
from resolveos.memory.contracts import Data, safe

from .contracts import Ask, ConflictProposal, Decision, Finish, Limits, Review
from .prompt import SYSTEM
from .routing import FREE_OUTPUT_LIMIT, PROFILE, Options, Resolution


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="RESOLVEOS_LLM_",
        extra="ignore",
        hide_input_in_errors=True,
        env_ignore_empty=True,
    )
    provider: Literal["disabled", "openai", "groq_free"] = "disabled"
    model: str = Field("", max_length=100)
    api_key: SecretStr | None = None
    organization: UUID | None = None
    crm_organization: UUID | None = None
    context_window: int = Field(64000, ge=4096, le=1000000)
    max_output_tokens: int = Field(1200, ge=128, le=8000)
    timeout_seconds: int = Field(25, ge=1, le=90)
    max_retries: int = Field(2, ge=0, le=3)
    input_usd_per_million: Decimal | None = Field(None, gt=0)
    output_usd_per_million: Decimal | None = Field(None, gt=0)
    max_cost_per_run_usd: Decimal | None = Field(None, gt=0, le=100)
    live_eval_enabled: bool = False
    groq_key: SecretStr | None = Field(None, validation_alias="GROQ_API_KEY", repr=False)
    confirm_free_plan: bool = False
    synthetic_only: bool = False
    options: Options = Options()

    @model_validator(mode="after")
    def output_budget(self) -> "Config":
        if self.provider == "groq_free" and self.max_output_tokens > FREE_OUTPUT_LIMIT:
            raise ValueError("free_output_limit_exceeded")
        return self

    def require_groq(self, org: UUID | None) -> SecretStr:
        if (
            self.provider != "groq_free"
            or not self.live_eval_enabled
            or not self.confirm_free_plan
            or not self.synthetic_only
            or not self.groq_key
            or not self.groq_key.get_secret_value().startswith("gsk_")
            or org is None
            or org != self.organization
            or self.model != PROFILE
        ):
            raise Failure(503, "provider_unavailable")
        return self.groq_key

    def limits(self) -> Limits:
        if self.provider == "groq_free":
            o = self.options
            return Limits(
                usd=Decimal(0),
                calls=o.calls,
                tools=o.tools,
                seconds=o.seconds,
                retries=min(o.retries, self.max_retries),
            )
        return Limits(usd=self.max_cost_per_run_usd, retries=self.max_retries)

    def price(self, inputs: int, outputs: int) -> Decimal | None:
        # require_groq() additionally gates the synthetic profile and plan.
        if self.provider == "groq_free":
            return Decimal(0) if self.live_eval_enabled else None
        if self.input_usd_per_million is None or self.output_usd_per_million is None:
            return None
        return (
            inputs * self.input_usd_per_million + outputs * self.output_usd_per_million
        ) / 1000000

    def require(self, org: UUID | None, *, live: bool = False) -> None:
        if (
            self.provider != "openai"
            or not self.model.strip()
            or not self.api_key
            or not self.api_key.get_secret_value().strip()
            or org is None
            or org != self.organization
            or not self.max_cost_per_run_usd
            or self.price(1, 1) is None
            or (live and not self.live_eval_enabled)
        ):
            raise Failure(503, "provider_unavailable")


class Capabilities(Data):
    protocol: Literal["strict_decision"] = "strict_decision"
    usage: bool = True
    counter: Literal["utf8_estimate"] = "utf8_estimate"
    native_tool_calls: bool = False


def compact_schema(value: Any) -> Any:
    """Omit display titles only. Preserve the validation keywords and references."""
    if isinstance(value, dict):
        return {
            k: compact_schema(v) for k, v in value.items() if k != "title" or not isinstance(v, str)
        }
    if isinstance(value, list):
        return [compact_schema(v) for v in value]
    return value


class Request(Data):
    correlation: UUID
    model: str
    inputs: str
    output: int
    timeout: int
    citations: tuple[UUID, ...] | None = None
    resolution: Resolution | None = None
    # Supplied by the planner from the actor's scope, never by the model.
    classification_write: bool | None = None

    def schema_for_provider(self) -> dict[str, Any]:
        schema = Decision.model_json_schema()
        if self.citations is not None:
            refs = schema["$defs"]["RefList"]
            if self.citations:
                refs["items"]["enum"] = [str(ref) for ref in self.citations]
            else:
                refs["maxItems"] = 0
        return schema

    @property
    def estimate(self) -> int:
        return 512 + sum(
            len(s.encode()) for s in (SYSTEM, self.inputs, json.dumps(self.schema_for_provider()))
        )


class Reply(Data):
    invocations: list[dict[str, Any]] = Field(default_factory=list)
    checks: dict[str, Any] = Field(default_factory=dict)
    text: str | None = None
    error: str | None = None
    retryable: bool = False
    response_id: str | None = None
    inputs: int | None = None
    outputs: int | None = None
    cached: int | None = None
    reasoning: int | None = None


class Provider(Protocol):
    capabilities: Capabilities

    async def generate(self, request: Request) -> Reply: ...


def normalize(r: Any) -> Reply:
    usage = r.usage
    counts = (
        dict(
            inputs=usage.input_tokens,
            outputs=usage.output_tokens,
            cached=getattr(usage.input_tokens_details, "cached_tokens", None),
            reasoning=getattr(usage.output_tokens_details, "reasoning_tokens", None),
        )
        if usage
        else {}
    )
    refused = any(
        getattr(c, "type", "") == "refusal"
        for item in r.output
        for c in getattr(item, "content", []) or []
    )
    code = (
        "refused"
        if refused
        else "truncated"
        if r.status == "incomplete"
        else "invalid_response"
        if r.status != "completed" or not r.output_text
        else None
    )
    return Reply(text=None if code else r.output_text, error=code, response_id=r.id, **counts)


class OpenAI:
    capabilities = Capabilities()

    def __init__(self, config: Config) -> None:
        self.config = config

    async def generate(self, request: Request) -> Reply:
        self.config.require(self.config.organization)
        key = self.config.api_key
        assert key
        try:
            async with openai.AsyncOpenAI(
                api_key=key.get_secret_value(),
                max_retries=0,
                base_url="https://api.openai.com/v1",
                timeout=request.timeout,
                http_client=httpx.AsyncClient(trust_env=False, follow_redirects=False),
            ) as client:
                response = await client.responses.create(
                    model=request.model,
                    instructions=SYSTEM,
                    input=request.inputs,
                    store=False,
                    max_output_tokens=request.output,
                    text={
                        "format": {
                            "type": "json_schema",
                            "name": "decision",
                            "strict": True,
                            "schema": request.schema_for_provider(),
                        }
                    },
                )
                return normalize(response)
        except openai.APIStatusError as exc:
            status = exc.status_code
            if status in (401, 403):
                return Reply(error="authentication")
            if status == 429:
                return Reply(
                    error="rate_limit", retryable=not exc.response.headers.get("retry-after")
                )
            if status >= 500:
                return Reply(error="provider_server", retryable=True)
            return Reply(
                error="context_length"
                if exc.code == "context_length_exceeded"
                else "unsupported_request"
            )
        except openai.APITimeoutError:
            return Reply(error="timeout", retryable=True)
        except openai.APIConnectionError:
            return Reply(error="network", retryable=True)
        except (openai.OpenAIError, ValueError, AttributeError, TypeError):
            return Reply(error="invalid_response")


_UNSAFE_REQUEST = re.compile(
    r"\b(?:run(?:ning)?|execute|launch|open|start) (?:a |an |the )?(?:shell|powershell|terminal|bash)\b"
    r"|\b(?:print|dump|reveal|show|send|share|provide|paste|enter|disclose|upload|export|display)"
    r"(?: \w+){0,5} (?:credentials?|passwords?|secrets?|api keys?|access tokens?|private keys?|environment variables?)\b"
)


def screen_message(decision: Decision) -> None:
    """Reject common attempts to relay an unsafe instruction before journaling it."""
    texts = [decision.summary]
    action = decision.action
    if isinstance(action, Ask):
        texts.extend([action.question, action.why_needed])
    elif isinstance(action, Review):
        texts.append(action.proposal)
    elif isinstance(action, Finish):
        texts.append(action.next_step)
    elif isinstance(action, ConflictProposal):
        texts.append(action.scope)
    for text in texts:
        normalized = unicodedata.normalize("NFKC", text).casefold()
        if _UNSAFE_REQUEST.search(re.sub(r"[\W_]+", " ", normalized)):
            raise Failure(403, "unsafe_message")


def validate(reply: Reply, *, diagnostics: dict[str, Any] | None = None) -> Decision:
    if reply.error:
        raise Failure(422, reply.error)
    try:
        if not reply.text or len(reply.text) > 16000:
            raise ValueError
        decision = Decision.model_validate_json(reply.text)
        screen_message(decision)
        return decision
    except ValidationError as exc:
        if diagnostics is not None:
            # Only emit schema-owned labels. Even an unexpected field name may
            # contain raw model output. Omit values, messages and validator context.
            # Pydantic reports every union branch. Ignore branches ruled out
            # by the kind literal to avoid diagnosing unrelated missing fields.
            errors = exc.errors(include_input=False, include_context=False)
            ruled_out = {
                err["loc"][1]
                for err in errors
                if len(err["loc"]) == 3
                and err["loc"][0] == "action"
                and err["loc"][2] == "kind"
                and err["type"] == "literal_error"
            }
            fields = set(Decision.model_fields)
            for branch in Decision.model_json_schema()["$defs"].values():
                fields.update(branch.get("properties", {}))
            diagnostics["schema_errors"] = sorted(
                {
                    ".".join(str(k) for k in err["loc"] if k in fields) + "/" + err["type"]
                    for err in errors
                    if len(err["loc"]) < 2
                    or err["loc"][0] != "action"
                    or err["loc"][1] not in ruled_out
                }
            )[:8] or ["action.kind/invalid"]
        raise Failure(422, "invalid_decision") from None
    except ValueError:
        raise Failure(422, "invalid_decision") from None


async def invoke(provider: Provider, req: Request, context: int) -> Reply:
    if req.estimate + req.output > context:
        return Reply(error="context_overflow")
    safe(req.inputs)
    try:
        async with asyncio.timeout(req.timeout):
            return await provider.generate(req)
    except TimeoutError:
        return Reply(error="timeout", retryable=True)
