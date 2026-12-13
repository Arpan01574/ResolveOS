"""Operator-enrolled, read-only source capability. No arbitrary checkout paths."""

import os
from uuid import UUID

from sqlalchemy import select

from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.memory.contracts import safe
from resolveos.memory.store import Unit
from resolveos.sandbox.workspace import Files, digest, snapshot

from .contracts import Objective
from .models import Attempt, Investigation, Publication, Verification

REPOSITORY = "CollectCRM"
DATASET = "collectcrm-seed-v1"
VERSION = "protected-http-v1"


def approved(u: Unit, baseline: str | None = None) -> Files:
    u.require(Role.ADMIN, Role.ENGINEER)
    if os.getenv("RESOLVEOS_ENGINEERING_ORG") != str(u.org):
        raise Failure(403, "repository_not_delegated")
    try:
        files = snapshot()
    except (ValueError, OSError):
        raise Failure(503, "repository_unavailable") from None
    sha = digest(files)
    if os.getenv("RESOLVEOS_ENGINEERING_BASELINE") != sha or (baseline and baseline != sha):
        raise Failure(409, "stale_baseline")
    return files


async def enroll(u: Unit, run: UUID, spec: Objective) -> None:
    files = approved(u)
    safe(spec.model_dump_json())
    if (
        spec.observed.strip().casefold() == spec.expected.strip().casefold()
        or min(len(spec.observed.strip()), len(spec.expected.strip())) < 8
    ):
        raise Failure(422, "ambiguous_objective")
    await u.insert(
        Investigation(
            **u.keys,
            run_id=run,
            repository=REPOSITORY,
            baseline=digest(files),
            profile=spec.profile,
            objective=spec.model_dump() | dict(dataset=DATASET, version=VERSION),
        )
    )


async def investigation(u: Unit, run: UUID) -> Investigation:
    row = await u.db.scalar(
        select(Investigation).where(
            Investigation.organization_id == u.org,
            Investigation.issue_id == u.issue,
            Investigation.run_id == run,
            Investigation.actor_id == u.actor,
        )
    )
    if (
        not row
        or row.repository != REPOSITORY
        or row.objective.get("version") != VERSION
        or row.objective.get("dataset") != DATASET
    ):
        raise Failure(404, "investigation_unavailable")
    return row


async def entries[T: (Attempt, Verification, Publication)](
    u: Unit, i: Investigation, model: type[T]
) -> list[T]:
    return list(
        await u.db.scalars(
            select(model)
            .where(
                model.organization_id == u.org,
                model.issue_id == u.issue,
                model.actor_id == i.actor_id,
                model.investigation_id == i.id,
            )
            .order_by(model.created_at)
            .limit(5)
        )
    )
