"""Local readiness and an operator-only catalog check. No completions or retries."""

import hashlib
import sqlite3
from time import time

import httpx

from resolveos.agent.gateway import Config
from resolveos.agent.quota import Blocked, DailyExhausted, Ledger
from resolveos.agent.routing import GUARD, MODELS
from resolveos.core.errors import Failure


def credential_tag(config: Config) -> str:
    if not config.groq_key:
        return ""
    return hashlib.sha256(config.groq_key.get_secret_value().encode()).hexdigest()[:24]


def catalog(config: Config) -> dict[str, object]:
    tag = credential_tag(config)
    if not tag or not config.groq_key:
        raise Blocked("credential_missing")
    ledger = Ledger(config.options)
    if not ledger.options.ledger.is_file():
        raise Blocked("accounting_unavailable")
    ticket = ledger.reserve_catalog(tag)
    status = 0
    result = "unknown"
    public: dict[str, object] = {}
    try:
        response = httpx.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": "Bearer " + config.groq_key.get_secret_value()},
            timeout=15,
            trust_env=False,
            follow_redirects=False,
        )
        status = response.status_code
        if status == 200:
            ids = {m["id"] for m in response.json()["data"] if m.get("active", True)}
            if ids:
                result = "authenticated"
                public["models"] = {k: k in ids for k in MODELS}
        else:
            result = {
                401: "authentication_rejected",
                403: "permission_denied",
                429: "provider_rate_limit",
                400: "invalid_request",
            }.get(status, "provider_error")
        public["limit_headers"] = {
            k: v
            for k, v in response.headers.items()
            if k.startswith("x-ratelimit-") and v.isdecimal()
        }
        public["scope_headers"] = [
            k for k in response.headers if "organization" in k or "project" in k
        ]
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        result = "unverified"
    finally:
        with ledger.transaction() as db:
            db.execute(
                "UPDATE provider_checks SET status=?,result=? WHERE id=? AND status IS NULL",
                (status, result, ticket),
            )
    return dict(status=status, result=result, **public)


def authenticate(config: Config, *, tracked_only: bool = False) -> dict[str, object]:
    """Authenticate a replacement without recharging a checked key or resetting a campaign."""
    config.require_groq(config.organization)
    campaign = config.options.campaign
    if not campaign:
        raise Failure(409, "campaign_required")
    tag = credential_tag(config)
    ledger = Ledger(config.options)
    try:
        with ledger.snapshot() as db:
            tracked = (
                db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='provider_checks' AND type='table'"
                ).fetchone()
                and db.execute(
                    "SELECT 1 FROM provider_checks WHERE campaign=? LIMIT 1", (campaign,)
                ).fetchone()
            )
            # A resume may renew an enrolled campaign's existing authentication.
            # Only an explicit operator check may enroll a campaign in metadata calls.
            if not tracked and tracked_only:
                return {"result": "not_enrolled"}
            if tracked:
                row = db.execute(
                    "SELECT status,result FROM provider_checks WHERE campaign=? AND credential_tag=?",
                    (campaign, tag),
                ).fetchone()
                if row:
                    if row[0] != 200 or row[1] != "authenticated":
                        raise Failure(409, "credential_reconciliation_required")
                    return {"status": 200, "result": "authenticated", "cached": True}
        result = catalog(config)
    except Blocked as exc:
        raise Failure(409, exc.code) from None
    except (sqlite3.Error, OSError):
        raise Failure(503, "accounting_unavailable") from None
    if result.get("result") != "authenticated" or result.get("status") != 200:
        raise Failure(503, "credential_not_authenticated")
    return {**result, "cached": False}


def diagnostics(config: Config) -> dict[str, object]:
    """Local observation only. Never send the key, a fingerprint or raw output to a client."""
    opts = config.options
    state: dict[str, object] = {
        "provider": config.provider,
        "credential": "loaded_unverified" if config.groq_key else "missing",
        "account_scope": "unverified",
        "campaign": "unset",
        "engineering": "unavailable",
        "guard_backend": opts.guard_backend,
        "screen_limit": opts.scans,
    }
    if not opts.campaign:
        return state
    ledger = Ledger(opts)
    try:
        with ledger.snapshot() as db:
            probes = 0
            params = (opts.campaign,)
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='provider_checks'").fetchone():
                probes = db.execute(
                    "SELECT count(*) FROM provider_checks WHERE campaign=?", params
                ).fetchone()[0]
                row = db.execute(
                    "SELECT result FROM provider_checks WHERE campaign=? AND credential_tag=?",
                    (*params, credential_tag(config)),
                ).fetchone()
                if row and row[0] in {
                    "authenticated",
                    "authentication_rejected",
                    "permission_denied",
                    "provider_rate_limit",
                    "invalid_request",
                }:
                    state["credential"] = row[0]
            if (
                opts.guard_backend == "local"
                and db.execute("SELECT 1 FROM sqlite_master WHERE name='local_screens'").fetchone()
            ):
                done, local_tokens, errors = db.execute(
                    """SELECT coalesce(sum(completed),0),coalesce(sum(tokens),0),
                count(*) FILTER(WHERE outcome in ('started','error')) FROM local_screens WHERE campaign=?""",
                    params,
                ).fetchone()
                state.update(
                    local_windows=done, local_classifier_tokens=local_tokens, local_errors=errors
                )
            calls, units = db.execute(
                "SELECT count(*),coalesce(sum(max(tokens,reserved_input+reserved_output)),0) FROM calls WHERE campaign=?",
                params,
            ).fetchone()
            state.update(requests=probes + calls, reserved_units=units, campaign_id=opts.campaign)
            if opts.recovery_stop:
                state["recovery_left"] = max(0, opts.recovery_stop - probes - calls)
            if (opts.protect_repair or opts.recovery_stop) and config.organization:
                state["review_check"] = (
                    ledger.review_status(db, config.organization, opts.repair_campaign)
                    if opts.repair_campaign
                    else ledger.engineering_review(db, config.organization)
                )
            policy = db.execute(
                "SELECT requests,tokens FROM campaign_policy WHERE campaign=?", params
            ).fetchone()
            request_limit = min(opts.campaign_calls, policy[0]) if policy else opts.campaign_calls
            unit_limit = min(opts.campaign_tokens, policy[1]) if policy else opts.campaign_tokens
            state.update(
                requests_left=max(0, request_limit - probes - calls),
                reserved_units_left=max(0, unit_limit - units),
            )
            last = db.execute(
                "SELECT status,outcome FROM calls WHERE campaign=? ORDER BY created DESC LIMIT 1",
                params,
            ).fetchone()
            if last:
                state["last_model_response"] = {
                    200: "received",
                    400: "invalid_request",
                    401: "authentication_rejected",
                    403: "permission_denied",
                    429: "provider_rate_limit",
                }.get(last[0], "unverified")
                if last[0] == 200 and last[1] in {
                    "ambiguous_classification",
                    "verification_disagreement",
                    "invalid_response",
                    "invalid_decision",
                    "incomplete_support",
                    "invented_citation",
                }:
                    state["last_model_response"] = last[1]
                if last[0] == 400 and last[1] in {
                    "json_validate_failed",
                    "tool_use_failed",
                    "invalid_messages",
                    "unsupported_schema",
                    "reasoning_parameter",
                    "token_parameter",
                }:
                    state["last_model_response"] = last[1]
            now = time()
            balances = {}
            for model in MODELS:
                if opts.guard_backend == "local" and model == GUARD:
                    continue
                _, rpd, _, tpd = opts.quota(model)
                used, spent = db.execute(
                    """SELECT coalesce(sum(requests),0),coalesce(sum(tokens),0) FROM (
                    SELECT requests,tokens FROM rolling_prior WHERE model=? AND expires>?
                    UNION ALL SELECT 1,tokens FROM rolling_calls WHERE model=? AND created>?)""",
                    (model, now, model, now - 86400),
                ).fetchone()
                balances[model] = dict(requests=max(0, rpd - used), units=max(0, tpd - spent))
            state["remaining"] = balances
            # A validated grant can change the usable balance without changing
            # the persisted base policy. Show the same limits as the owner preview.
            allowance = ledger.inspect_campaign(db)
            state.update(
                campaign="headroom",
                requests_left=allowance["requests_left"],
                reserved_units_left=allowance["reservation_left"],
            )
        ledger.preflight(readonly=True)
        state["engineering"] = "capacity_available"
    except Blocked as exc:
        if state["campaign"] == "unset":
            state["campaign"] = exc.code
        state["engineering"] = exc.code
        if isinstance(exc, DailyExhausted):
            state["eligible_utc"] = exc.eligible_utc.isoformat() if exc.eligible_utc else None
            state["constrained_models"] = {
                m: dict(available=v.units_left, required=v.units_needed)
                for m, v in exc.models.items()
            }
    except (sqlite3.Error, OSError):
        state["engineering"] = "ledger_unavailable"
    return state
