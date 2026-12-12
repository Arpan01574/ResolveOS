"""The only supported Groq roles. Task selection is local and never grants authority."""

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from pydantic import Field, model_validator

from resolveos.memory.contracts import Data

PRIMARY = "openai/gpt-oss-120b"
ROUTINE = "openai/gpt-oss-20b"
SECONDARY = "qwen/qwen3.8-27b"
SAFETY = "openai/gpt-oss-safeguard-20b"
GUARD = "meta-llama/llama-prompt-guard-2-86m"
PROFILE = "groq-multi-v1"


class Task(StrEnum):
    CLASSIFY = "classification"
    INTENT = "intent"
    COMPLEXITY = "complexity"
    CLARIFY = "clarification"
    SUMMARY = "summary"
    REWRITE = "rewrite"
    REASON = "reasoning"
    PLAN = "planning"
    SELECT = "tool_selection"
    REPAIR = "patch_generation"
    SECOND = "secondary_reasoning"
    VERIFY = "verification"
    VISUAL = "visual"
    SAFETY = "safety"
    SCREEN = "screen"


@dataclass(frozen=True)
class Model:
    mode: Literal["strict", "best_effort", "score"]
    tasks: tuple[Task, ...]
    effort: str
    window: int
    quota: tuple[int, int, int, int]


_SIMPLE = (
    Task.CLASSIFY,
    Task.INTENT,
    Task.COMPLEXITY,
    Task.CLARIFY,
    Task.SUMMARY,
    Task.REWRITE,
    Task.SELECT,
)
_COMPLEX = (Task.REASON, Task.PLAN)
_STANDARD = (30, 1000, 8000, 200000)
MODELS = {
    ROUTINE: Model("strict", _SIMPLE, "low", 32000, _STANDARD),
    PRIMARY: Model("strict", _COMPLEX + _SIMPLE + (Task.REPAIR,), "low", 32000, _STANDARD),
    SECONDARY: Model(
        "strict",
        (Task.VERIFY, Task.SECOND, Task.VISUAL) + _COMPLEX + _SIMPLE,
        "none",
        32000,
        _STANDARD,
    ),
    SAFETY: Model("best_effort", (Task.SAFETY,), "low", 8192, (3, 1000, 2000, 200000)),
    GUARD: Model("score", (Task.SCREEN,), "", 512, (30, 14400, 15000, 500000)),
}
DEFAULTS = {task: next(m for m, info in MODELS.items() if task in info.tasks) for task in Task}

# A screened investigation, diagnosis, edit, one alternate edit and independent review.
# Counts are floors inside the existing cap. Each slot protects its full request ceiling.
REPAIR_FLOORS = {
    Task.SELECT: 5,
    Task.REASON: 2,
    Task.REPAIR: 2,
    Task.VERIFY: 1,
    Task.SAFETY: 8,
    Task.SCREEN: 48,
}


class Options(Data):
    ledger: Path = Path(".resolve_cache/groq.sqlite3")
    quotas: dict[str, tuple[int, int, int, int]] = {}
    reserve: float = Field(0.10, ge=0, lt=1)
    routes: dict[Task, str] = {}
    # Midpoint between highest benign and lowest hostile on the initial probes.
    threshold: float = Field((0.0007713253144174814 + 0.9993723034858704) / 2, gt=0, lt=1)
    calls: int = Field(8, ge=1, le=24)
    retries: int = Field(2, ge=0, le=2)
    scans: int = Field(32, ge=1, le=128)
    assessments: int = Field(3, ge=1, le=8)
    tools: int = Field(8, ge=1, le=20)
    seconds: int = Field(120, ge=1, le=600)
    timeout: int = Field(25, ge=1, le=90)
    cache_seconds: int = Field(120, ge=0, le=600)
    quota_wait_seconds: int = Field(60, ge=0, le=60)
    guard_revision: str = Field("prompt-guard-2-86m-v1", min_length=1, max_length=96)
    guard_policy: str = Field("full-content-v1", min_length=1, max_length=96)
    campaign: str | None = Field(None, pattern="^[a-z0-9_-]{1,50}$")
    campaign_calls: int = Field(32, ge=1, le=80)
    campaign_tokens: int = Field(60000, ge=1, le=450000)
    allocations: dict[Task, int] = {}
    protect_repair: bool = False
    recovery_stop: int | None = Field(None, ge=1, le=80)
    repair_campaign: str | None = Field(None, pattern="^[a-z0-9_-]{1,50}$")

    @model_validator(mode="after")
    def valid(self) -> "Options":
        if bool(self.recovery_stop) != bool(self.repair_campaign) or (
            self.recovery_stop
            and (
                not self.campaign
                or self.repair_campaign == self.campaign
                or self.recovery_stop > self.campaign_calls
                or self.protect_repair
            )
        ):
            raise ValueError("invalid_recovery_budget")
        if self.protect_repair and not self.campaign:
            raise ValueError("campaign_required")
        if self.allocations and (
            not self.campaign
            or any(task == Task.VISUAL or n <= 0 for task, n in self.allocations.items())
            or sum(self.allocations.values()) > self.campaign_calls
        ):
            raise ValueError("invalid_campaign_allocation")
        for task, model in self.routes.items():
            if model not in MODELS or task not in MODELS[model].tasks:
                raise ValueError("incompatible_task")
        for key, limits in self.quotas.items():
            if key not in MODELS or min(limits) < 1:
                raise ValueError("invalid_quota")
        return self

    def quota(self, model: str) -> tuple[int, int, int, int]:
        rpm, rpd, tpm, tpd = self.quotas.get(model, MODELS[model].quota)
        return rpm, rpd, tpm, int(tpd * (1 - self.reserve))

    def targets(self, task: Task) -> tuple[str, ...]:
        model = self.routes.get(task, DEFAULTS[task])
        other = {PRIMARY: SECONDARY, ROUTINE: PRIMARY}.get(model)
        return (model, other) if other and task in MODELS[other].tasks else (model,)


class Resolution(Data):
    id: UUID
    visibility: str = ""
    engineering: bool = False
    calls: int = 8
    retries: int = 2
    inputs: int = 480000
    outputs: int = 16000
    # Retry slots already consumed outside the model gateway (e.g. by a CRM retry).
    external_retries: int = 0
    extra_inputs: int = 480000
    extra_outputs: int = 16000


def select(data: dict[str, Any]) -> tuple[Task, str]:
    u = data["untrusted"]
    recent = u.get("recent", [])
    rechecked = u.get("rechecked")
    if (
        rechecked
        and recent
        and all(row["status"] == "SUCCEEDED" for row in recent)
        and len(u.get("human", [])) == 1
        and u["human"][0].get("status") == "ANSWER"
        and u["human"][0].get("response")
        and len(u.get("messages", [])) <= 2
        and not u.get("plan")
    ):
        # Existing scoped evidence can support a routine lookup or classification.
        # New conflicting observations and technical diagnosis retain the complex route.
        last_action = (recent[-1].get("decision") or {}).get("action", {})
        if u.get("classification", {}).get("committed") and last_action.get("kind") == "CLASSIFY":
            return Task.SUMMARY, "summarize_committed_classification"
        if not u.get("classification"):
            if all(row.get("id") in rechecked for row in recent):
                return Task.SELECT, "rechecked_lookup"
            if last_action.get("tool") == "archive" and all(
                row.get("id") in rechecked for row in recent[:-1]
            ):
                return Task.CLASSIFY, "scoped_classification"
    if recent:
        last = recent[-1]
        if last["status"] != "SUCCEEDED":
            return Task.REASON, "prior_failure"
        if (last.get("decision") or {}).get("action", {}).get("kind") == "CALL_TOOL":
            return Task.REASON, "synthesize_observation"
    answers = u.get("human", [])
    if (
        len(answers) == 1
        and answers[0].get("status") == "ANSWER"
        and answers[0].get("response")
        and len(u.get("messages", [])) <= 2
        and not u.get("classification")
        and not u.get("plan")
        and all(
            (r.get("decision") or {}).get("action", {}).get("kind") == "ASK_USER" for r in recent
        )
    ):
        return Task.SELECT, "answered_clarification"
    if answers or len(u.get("messages", [])) > 1:
        return Task.REASON, "reconcile_history"
    text = u.get("objective", "").casefold()
    if (
        not recent
        and not u.get("classification")
        and not u.get("plan")
        and len(text.split()) <= 12
        and re.search(r"\b(incorrect|wrong|inaccurate)\b", text)
        and not re.search(
            r"\d|\b(why|policy|compare|blocked|contradict\w*|investigate|instead|cause)\b", text
        )
    ):
        return Task.CLARIFY, "missing_scope"
    if (
        re.search(
            r"\b(policy|policies|mismatch|discrepancy|incorrect|wrong|contradict\w*|why|blocked|compare|investigate|root cause|instead|what if)\b",
            text,
        )
        or len(text) > 300
    ):
        return Task.REASON, "complex_or_ambiguous"
    if re.search(r"\b(plan|strategy|alternatives)\b", text):
        return Task.PLAN, "planning_request"
    if re.search(r"\b(diagnose|audit|trace|reconcile)\b", text):
        return Task.SELECT, "diagnostics"
    if len(text.split()) < 5 or re.search(r"\b(improve|better|unclear|help)\b", text):
        return Task.CLARIFY, "underspecified"
    if re.search(r"\b(summarize|summarise|recap)\b", text):
        return Task.SUMMARY, "summary_request"
    return Task.CLASSIFY, "routine_intake"
