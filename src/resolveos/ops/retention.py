"""Only stopped pulses and retired, unattached scratch metadata are eligible."""

import json
import time
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from resolveos.agent.models import Payload
from resolveos.flow.models import Pulse
from resolveos.sandbox.workspace import bounded, root, safe


def retired(folder: Path, cutoff: float) -> int:
    # No recursive removal, glob expansion, user-supplied path or issue-linked content.
    try:
        if str(UUID(folder.name)) != folder.name or not safe(folder).is_dir():
            return 0
        path = folder / "workspace.json"
        if list(folder.iterdir()) != [path]:
            return 0
        raw = bounded(path, 2048)
        doc = json.loads(raw)
        if not isinstance(doc, dict) or set(doc) != {
            "id",
            "created_at",
            "issue_id",
            "patch_id",
            "status",
            "baseline_digest",
            "candidate_digest",
        }:
            return 0
        if (
            doc["status"] != "DISCARDED"
            or doc["issue_id"] is not None
            or doc["id"] != folder.name
            or path.stat().st_mtime >= cutoff
        ):
            return 0
        if not all(
            isinstance(doc[k], str) and len(doc[k]) == 64 and int(doc[k], 16) >= 0
            for k in ("baseline_digest", "candidate_digest")
        ):
            return 0
        return len(raw)
    except (ValueError, OSError):
        return 0


async def retention(db: AsyncSession, org: UUID, *, days: int = 30, apply: bool = False) -> Payload:
    if not 1 <= days <= 3650:
        raise ValueError("Invalid retention age")
    if not await db.scalar(text("SELECT is_active FROM organizations WHERE id=:id"), {"id": org}):
        raise ValueError("Invalid organization")
    cutoff = time.time() - days * 86400
    scope = Pulse.organization_id == org
    eligible = (scope, Pulse.running.is_(False), Pulse.beat < func.now() - timedelta(days=days))
    count = select(func.count()).select_from(Pulse)
    total = await db.scalar(count.where(scope)) or 0
    old = await db.scalar(count.where(*eligible)) or 0
    if apply and old:
        await db.execute(delete(Pulse).where(*eligible))
    # Scratch is host-local, so check references across the entire database.
    kept = removed = size = 0
    for folder in root().iterdir():
        if folder.name == ".controller.lock":
            continue
        length = retired(folder, cutoff)
        if not length or await db.scalar(
            text("""SELECT EXISTS(
            SELECT FROM engineering_attempts WHERE workspace=:id
            UNION ALL SELECT FROM engineering_verifications WHERE workspace=:id
            UNION ALL SELECT FROM memory_evidence WHERE position(:name in reference)>0
            UNION ALL SELECT FROM agent_actions WHERE position(:name in observation::text)>0
            )"""),
            {"id": UUID(folder.name), "name": folder.name},
        ):
            kept += 1
            continue
        if apply:
            if retired(folder, cutoff) != length:
                raise ValueError("Changed inventory")
            (folder / "workspace.json").unlink()
            folder.rmdir()
        removed += 1
        size += length
    return dict(
        mode="apply" if apply else "preview",
        days=days,
        eligible_pulses=old,
        protected_pulses=total - old,
        protected_artifacts=kept,
        eligible_artifacts=removed,
        bytes=size,
        retained=[
            "active_or_recent",
            "scope_or_reference",
            "receipt_or_unknown",
            "all_business_history",
        ],
    )
