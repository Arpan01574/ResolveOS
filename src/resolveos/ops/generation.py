"""Non-secret process identity. Freeze code at import, never label old code as a new build."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

from resolveos.agent.gateway import Config
from resolveos.flow.contracts import Settings


def build() -> tuple[str, str]:
    root = Path(__file__).resolve().parents[1]
    fingerprint = hashlib.sha256()
    for file in sorted(root.rglob("*.py")):
        fingerprint.update(
            file.relative_to(root).as_posix().encode()
            + b"\0"
            + file.read_bytes().replace(b"\r\n", b"\n")
        )
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, timeout=3, stderr=subprocess.DEVNULL, text=True
        ).strip()
    except (OSError, subprocess.SubprocessError):
        revision = "unversioned"
    return revision, fingerprint.hexdigest()


REVISION, SOURCE = build()


def generation(cfg: Config, flow: Settings) -> str:
    # Bind execution policy, not worker scheduling, process names or private credentials.
    policy = [
        SOURCE,
        cfg.model_dump(mode="json", exclude={"api_key", "groq_key"}),
        flow.model_dump(
            mode="json",
            include={
                "resume",
                "campaign",
                "investigation_issue",
                "continuation_run",
                "daily_retry_run",
                "transport_retry_run",
                "recovery_run",
                "recheck_run",
                "repair_profile",
                "remote",
            },
        ),
        os.getenv("RESOLVEOS_ENGINEERING_BASELINE"),
        os.getenv("RESOLVEOS_ENGINEERING_ORG"),
    ]
    if flow.unsent_action:
        policy.append({"unsent_action": str(flow.unsent_action)})
    return hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()


def identity() -> dict[str, str]:
    try:
        cfg, flow = Config(), Settings()
        return dict(
            revision=REVISION,
            source=SOURCE[:16],
            policy=generation(cfg, flow)[:16],
            provider=cfg.provider,
            profile=flow.repair_profile or "none",
            campaign=cfg.options.campaign or "none",
        )
    except ValueError:
        return dict(revision=REVISION, source=SOURCE[:16], policy="invalid", provider="invalid")
