"""Trusted operator interface. External writes and provider calls are never started here."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from uuid import UUID

import httpx
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker

from resolveos.api.router import ready
from resolveos.auth.service import authorize
from resolveos.core.config import Settings
from resolveos.core.errors import Failure
from resolveos.flow.contracts import Settings as WorkerSettings
from resolveos.memory.embeddings import FILES, checked
from resolveos.persistence.database import engine_for
from resolveos.persistence.models import User
from resolveos.sandbox.controller import exclusive
from resolveos.sandbox.workspace import capacity, digest, snapshot

from .backup import Cluster
from .retention import retention
from .status import integrations, metrics


def check(config: Settings, org: UUID) -> dict[str, object]:
    worker = WorkerSettings()
    result = integrations(org)
    url = make_url(config.database_url.get_secret_value())
    if url.username != "resolveos_app":
        raise Failure(422, "expected_runtime_role")
    if os.getenv("RESOLVEOS_ENGINEERING_ORG") == str(org):
        if digest(snapshot()) != os.getenv("RESOLVEOS_ENGINEERING_BASELINE"):
            raise Failure(422, "stale_baseline")
    if result["provider"] == "invalid" or result["github"] in {"invalid", "incomplete"}:
        raise Failure(422, "optional_configuration_invalid")
    return dict(
        database="runtime_role_configured",
        provider=result["provider"],
        campaign=result["campaign"],
        github=result["github"],
        worker=sorted(worker.enabled),
        resume=worker.resume,
        remote=worker.remote,
        artifact_bytes=capacity(),
        backlog=worker.backlog,
        concurrency=worker.concurrency,
        notifications="in_app",
        request_bytes=config.request_bytes,
    )


def local() -> dict[str, object]:
    result: dict[str, object] = {}
    try:
        engine = subprocess.check_output(
            ["docker", "version", "--format", "{{.Server.Os}}"],
            stderr=subprocess.DEVNULL,
            timeout=6,
        )
        result["docker"] = "linux_engine" if engine.strip() == b"linux" else "incompatible"
    except (OSError, subprocess.SubprocessError):
        result["docker"] = "unavailable"
    try:
        with httpx.Client(trust_env=False, timeout=3) as client:
            r = client.get("http://127.0.0.1:8100/health/ready")
            result["crm"] = (
                "ready"
                if r.status_code == 200 and r.json().get("status") == "ready"
                else "unavailable"
            )
    except (httpx.HTTPError, ValueError, AttributeError):
        result["crm"] = "unavailable"
    try:
        for name in FILES:
            checked(name)
        result["embeddings"] = "files_verified"
    except Exception:
        result["embeddings"] = "unavailable"
    return result


async def operate(args: argparse.Namespace) -> object:
    if args.command in {"backup", "restore-check"}:
        if not args.project:
            raise Failure(422, "project_required")
        cluster = Cluster(args.project)
        if args.command == "backup":
            return cluster.backup()
        if not args.id:
            raise Failure(422, "backup_id_required")
        with cluster.restore(args.id) as result:
            return result
    config = Settings()
    if args.command == "check":
        if not args.org:
            raise Failure(422, "organization_required")
        return check(config, args.org)
    engine = engine_for(config)
    try:
        async with async_sessionmaker(engine).begin() as db:
            await ready(db)
            if args.command == "health":
                return {"database": "ready", **local()}
            if not args.org or not args.actor:
                raise Failure(422, "organization_and_admin_required")
            user = await db.get(User, args.actor)
            if not user or not user.is_active:
                raise Failure(403, "forbidden")
            access = await authorize(db, user, args.org)
            report = await metrics(db, access)
            if args.command == "retention":
                with exclusive():
                    return await retention(db, args.org, days=args.days, apply=args.apply)
            if args.command == "jobs":
                return dict(
                    queue=report["queue"],
                    counts=report["counts"]["flow_jobs"],
                    workers=report["workers"],
                )
            return report
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=["check", "health", "metrics", "jobs", "retention", "backup", "restore-check"],
    )
    parser.add_argument("--org", type=UUID)
    parser.add_argument("--actor", type=UUID)
    parser.add_argument("--project")
    parser.add_argument("--id", type=UUID)
    parser.add_argument("--days", type=int, default=30)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if (args.apply or args.dry_run) and args.command != "retention":
        parser.error("maintenance flags apply to retention only")
    try:
        print(json.dumps(asyncio.run(operate(args)), default=str))
    except Failure as exc:
        sys.exit(exc.code)
    except Exception as exc:
        sys.exit(
            f"{args.command} failed ({type(exc).__name__}) - check configuration, access, storage and service health"
        )


if __name__ == "__main__":
    main()
