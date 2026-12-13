"""Local operator bridge. Authority is supplied separately from the model input."""

import hashlib
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from resolveos.agent.gateway import Config
from resolveos.agent.intake import Confirmation, stamp, submit, view
from resolveos.agent.quota import Ledger
from resolveos.agent.routing import PROFILE
from resolveos.agent.runtime import Runtime
from resolveos.agent.service import actions, get_run
from resolveos.core.config import DatabaseSettings
from resolveos.memory.store import Store
from resolveos.ops.generation import REVISION, SOURCE
from resolveos.persistence.models import Message

from .contracts import CASES, Status


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    scenario: str
    issue: UUID
    org: UUID
    owner: UUID
    campaign: str = Field(pattern=r"^[a-z0-9_-]{1,50}$")
    requests: int = Field(ge=1, le=80)
    units: int = Field(ge=1, le=450000)
    stage: Literal["investigation", "recovery", "product", "engineering"]
    report_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    source_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    authorization: UUID


def reconcile(rows, receipts, campaign):
    signed = {entry["id"]: entry for entry in receipts}
    if len(signed) != len(receipts):
        raise ValueError("duplicate receipt")
    seen = set()
    for row in rows:
        for event in row.usage.get("invocations", []):
            item = signed.get(event["id"])
            if (
                not item
                or item["resolution"] != str(row.run_id)
                or item["campaign"] != campaign
                or item["correlation"] != str(row.id)
                or event["id"] in seen
                or any(
                    item[k] != event[k]
                    for k in ("outcome", "inputs", "outputs", "task", "model", "status")
                )
            ):
                raise ValueError("receipt mismatch")
            seen.add(event["id"])
    if not seen or seen != set(signed) or any(item["outcome"] == "reserved" for item in receipts):
        raise ValueError("missing or unsettled live receipts")
    return dict(
        requests=len(seen),
        models=sorted({r["model"] for r in receipts}),
        reported_input=sum(r["inputs"] or 0 for r in receipts),
        reported_output=sum(r["outputs"] or 0 for r in receipts),
        unknown_usage=sum(r["inputs"] is None or r["outputs"] is None for r in receipts),
    )


def configured(args):
    location = Path(args.scope).resolve(strict=True)
    if (
        not location.is_relative_to((Path.cwd() / ".resolve_cache").resolve())
        or location.stat().st_size > 4096
    ):
        raise ValueError("use a private bounded scope file")
    scope = Scope.model_validate_json(location.read_bytes())
    cfg = Config()
    opts = cfg.options
    if (
        scope.scenario != args.scenario
        or args.scenario not in CASES
        or scope.source_sha256 != SOURCE
        or cfg.provider != "groq_free"
        or cfg.organization != scope.org
        or cfg.model != PROFILE
        or opts.campaign != scope.campaign
        or opts.campaign_calls != scope.requests
        or opts.campaign_tokens != scope.units
        or opts.ledger.resolve()
        != (Path.cwd() / ".resolve_cache/groq.sqlite3").resolve(strict=True)
        or (args.scenario != "S1" and (opts.recovery_stop or opts.protect_repair))
    ):
        raise ValueError("authorization scope mismatch")
    with Ledger(opts).snapshot() as ledger:
        policy = ledger.execute(
            "SELECT requests,tokens FROM campaign_policy WHERE campaign=?", (opts.campaign,)
        ).fetchone()
        if not policy or tuple(policy) != (scope.requests, scope.units):
            raise ValueError("authorized existing campaign required")
        if args.scenario != "S1" and any(
            ledger.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone()
            and ledger.execute(
                "SELECT 1 FROM " + name + " WHERE campaign=?", (scope.campaign,)
            ).fetchone()
            for name in ("recovery_limits", "repair_pool")
        ):
            raise ValueError("protected campaign")
    return scope, cfg


async def operate(args):
    scope, cfg = configured(args)
    opts = cfg.options
    commitment = hashlib.sha256(scope.model_dump_json().encode()).hexdigest()
    url = DatabaseSettings().database_url.get_secret_value()
    engine = create_async_engine(url, hide_parameters=True)
    try:
        store = Store(
            async_sessionmaker(engine, expire_on_commit=False), scope.org, scope.owner, scope.issue
        )
        agent = Runtime(store, url, cfg)
        base = dict(
            suite=args.scenario,
            source=SOURCE,
            revision=REVISION,
            issue=str(scope.issue),
            stage=scope.stage,
            authorization=str(scope.authorization),
            campaign=scope.campaign,
            status=Status.INCONCLUSIVE,
            completed=False,
            correct=None,
            adjudication="required",
        )
        async with store.transaction("operator_case") as u:
            first = await u.db.scalar(u.scoped(Message).where(Message.sequence_number == 1))
            if (
                not first
                or hashlib.sha256(first.content.encode()).hexdigest() != scope.report_sha256
            ):
                raise ValueError("scoped report changed")
            if args.receipt_run:
                r = await get_run(u, args.receipt_run)
                link = await stamp(u, r.id)
                if (
                    not link
                    or r.model != PROFILE
                    or link.detail.get("stage") != scope.stage
                    or link.detail.get("campaign") != scope.campaign
                    or link.detail.get("operator_scope") != commitment
                    or link.detail.get("source") != SOURCE
                    or link.detail.get("revision") != REVISION
                ):
                    raise ValueError("run identity mismatch")
                rows = await actions(u, r)
                with Ledger(opts).snapshot() as db:
                    receipts = [
                        dict(x)
                        for x in db.execute("select * from calls where resolution=?", (str(r.id),))
                    ]
                result = reconcile(rows, receipts, scope.campaign)
                return (
                    base
                    | result
                    | dict(
                        run=str(r.id),
                        started=True,
                        state=r.status,
                        classification=r.disposition.get("label"),
                        committed=bool(r.disposition.get("committed")),
                        support=r.disposition.get("evidence", []),
                        mode="live_receipts",
                    )
                )
        preview = await view(agent)
        if preview.get("stage") != scope.stage or not preview.get("binding"):
            return base | dict(
                status=Status.BLOCKED,
                started=False,
                blocker=preview.get("reason") or "stage_changed",
            )
        if not args.confirm_binding:
            return base | dict(
                status=Status.NOT_EXECUTED,
                started=False,
                preview={
                    k: preview[k]
                    for k in ("stage", "campaign", "requests_left", "reservation_left", "binding")
                },
            )
        if args.approve_case != scope.authorization:
            raise ValueError("explicit case authority required")
        if (
            not args.confirm_synthetic_scope
            or not args.confirm_free_plan
            or args.confirm_binding != preview["binding"]
        ):
            raise ValueError("current explicit confirmation required")
        queued = await submit(
            agent, Confirmation(binding=args.confirm_binding), operator_scope=commitment
        )
        return base | dict(started=False, queued=True, run=queued["id"], mode="owner_dispatch")
    finally:
        await engine.dispose()
