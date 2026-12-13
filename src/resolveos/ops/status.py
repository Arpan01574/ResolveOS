"""Bounded projections. No global counters, raw job payloads or external calls."""

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError
from pydantic_settings import SettingsError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from resolveos.agent.gateway import Config
from resolveos.agent.models import Payload
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.readiness import diagnostics
from resolveos.auth.permissions import Access, Permission
from resolveos.core.errors import Failure
from resolveos.engineering.target import Destination
from resolveos.memory.embeddings import FILES, ROOT

from .generation import identity


def integrations(org: UUID) -> Payload:
    result: Payload = dict(
        provider="disabled",
        campaign="unavailable",
        github="disabled",
        docker="requires_native_probe",
        crm="requires_native_probe",
        embeddings="missing",
    )
    try:
        if all((ROOT / Path(k).name).stat().st_size == size for k, (_, size) in FILES.items()):
            result["embeddings"] = "present_unverified"
    except OSError:
        pass
    try:
        dest = Destination()
        if dest.enabled and dest.organization == org:
            result["github"] = (
                "preview"
                if dest.dry_run
                else "configured"
                if dest.token
                and dest.repository
                and dest.publisher
                and dest.owner
                and dest.revision
                else "incomplete"
            )
    except (ValidationError, SettingsError):
        result["github"] = "invalid"
    try:
        cfg = Config()
        if cfg.organization != org:
            if cfg.organization is not None:
                result["provider"] = "organization_mismatch"
            return result
        if cfg.provider in ("disabled", "groq_free"):
            result["readiness"] = diagnostics(cfg)
        if cfg.provider == "disabled":
            return result
        if cfg.provider == "groq_free":
            cfg.require_groq(org)
            result["provider"] = "configured_free"
            if cfg.options.campaign and cfg.options.ledger.is_file():
                uri = cfg.options.ledger.resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True, timeout=0.2)) as db:
                    db.row_factory = sqlite3.Row
                    db.execute("BEGIN")
                    Ledger(cfg.options).inspect_campaign(db)
                    result["campaign"] = "headroom_unreserved"
        else:
            cfg.require(org)
            result["provider"] = "configured"
    except Blocked as exc:
        result["campaign"] = exc.code
    except (ValidationError, SettingsError, Failure):
        result["provider"] = "invalid"
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        result["campaign"] = "unreadable"
    return result


async def metrics(db: AsyncSession, access: Access) -> Payload:
    access.require(Permission.ORGANIZATION_USER_MANAGE)
    org = access.organization_id
    params = {"org": org}
    state: Payload = {}
    for table, column in (
        ("agent_runs", "status"),
        ("agent_actions", "status"),
        ("agent_interrupts", "status"),
        ("engineering_verifications", "status"),
        ("engineering_publications", "status"),
        ("flow_jobs", "state"),
        ("flow_attempts", "outcome"),
    ):
        rows = await db.execute(
            text(f"SELECT {column},count(*) FROM {table} WHERE organization_id=:org GROUP BY 1"),
            params,
        )
        state[table] = {k: v for k, v in rows}
    for table, condition in (
        ("product_revisions", "true"),
        ("product_plans", "true"),
        ("engineering_attempts", "true"),
        ("flow_notices", "read_at IS NULL"),
        ("flow_blockers", "resolved IS NULL"),
    ):
        state[table] = await db.scalar(
            text(f"SELECT count(*) FROM {table} WHERE organization_id=:org AND {condition}"), params
        )
    queue = (
        (
            await db.execute(
                text("""SELECT
      count(*) FILTER(WHERE state IN ('PENDING','RETRY') AND due<=now()) eligible,
      count(*) FILTER(WHERE state IN ('PENDING','RETRY') AND due>now()) scheduled,
      count(*) FILTER(WHERE state='RUNNING' AND expires<=now()) abandoned,
      max(extract(epoch FROM now()-due)::bigint) FILTER(WHERE state IN ('PENDING','RETRY') AND due<=now()) oldest_due_seconds
      FROM flow_jobs WHERE organization_id=:org"""),
                params,
            )
        )
        .mappings()
        .one()
    )
    history = (
        (
            await db.execute(
                text("""SELECT
      round(avg(delay_ms) FILTER(WHERE outcome='CLAIMED'))::bigint mean_delay_ms,
      round(avg(duration_ms) FILTER(WHERE outcome='SUCCEEDED'))::bigint mean_success_ms
      FROM flow_attempts WHERE organization_id=:org"""),
                params,
            )
        )
        .mappings()
        .one()
    )
    workers = await db.execute(
        text("""SELECT id,beat,profile,active,failures,
        CASE WHEN NOT running THEN 'stopped' WHEN deadline<=now() THEN 'stale' ELSE 'available' END AS health
        FROM worker_pulses WHERE organization_id=:org ORDER BY running DESC,beat DESC LIMIT 50"""),
        params,
    )
    remote = await db.scalar(
        text(
            "SELECT max(created_at) FROM flow_events WHERE organization_id=:org AND kind='PULL_OBSERVED'"
        ),
        params,
    )
    build = identity()
    profiles = [dict(w) for w in workers.mappings()]
    build["schema"] = str(await db.scalar(text("SELECT version_num FROM alembic_version")))
    active = [
        w["profile"].partition("@")[2]
        for w in profiles
        if w["health"] == "available" and "RESUME" in w["profile"]
    ]
    build["resume_workers"] = (
        "none"
        if not active
        else "matched"
        if all(g == build["policy"] for g in active)
        else "incompatible"
    )
    return dict(
        generation=build,
        organization_id=org,
        counts=state,
        queue=dict(queue) | dict(history),
        workers=profiles,
        last_remote_change=remote,
        integrations=await asyncio.to_thread(integrations, org),
    )
