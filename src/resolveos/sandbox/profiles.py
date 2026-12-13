"""Prebuilt, fixed execution profiles. No candidate-controlled commands."""

import json
import re
import secrets
import time
from pathlib import Path
from typing import Any

from .docker import Docker, Infrastructure, Output
from .outcome import Reading, ReportScope, observe

RUNNER = "collectcrm-runner:dev"
CHECK = "collectcrm-check:dev"
DB_IMAGE = "pgvector/pgvector:0.8.7-pg17"
REGRESSION = ("catalog", "records", "filter", "policy", "productivity")
DASH = ("failed", "pending", "refunded")
SUITES = {
    "crm_regression": REGRESSION,
    "collection_dashboard": REGRESSION + DASH,
    "date_boundary": REGRESSION + ("midnight",),
    "candidate_verification": REGRESSION + DASH + ("midnight",),
    "isolation": ("isolation",),
    "timeout_probe": ("timeout",),
}

PROBE = """import os, pathlib, json
p=pathlib.Path
assert os.getuid()==10001
assert not any(p(path).exists() for path in ['/var/run/docker.sock','/check.py','/app/.env','/app/src','/app/evaluation_fixtures','/app/sandbox_artifacts'])
assert not p('/app/.local-tools').exists()
assert set(os.listdir('/sys/class/net'))=={'lo'}
assert not any(k in os.environ for k in ['JWT_SECRET','DATABASE_URL','CRM_OWNER_PASSWORD','RESOLVEOS_SENTINEL'])
assert os.statvfs('/app').f_flag & os.ST_RDONLY
assert os.statvfs('/app/sample_crm').f_flag & os.ST_RDONLY
status=p('/proc/self/status').read_text()
assert 'NoNewPrivs:'+chr(9)+'1' in status and 'CapEff:'+chr(9)+'0000000000000000' in status
cg=p('/sys/fs/cgroup')
assert int((cg/'memory.max').read_text())==512*1024*1024
assert int((cg/'pids.max').read_text())==128
quota,period=map(int,(cg/'cpu.max').read_text().split())
assert quota==period
print(json.dumps({'isolation':True}))"""


def parse(output: Output, suite: str) -> dict[str, bool]:
    if output.code not in (0, 1) or output.stdout_truncated:
        raise Infrastructure("verifier_exit")
    try:
        results: Any = json.loads(output.stdout)
    except ValueError:
        raise Infrastructure("missing_verifier_report") from None
    if (
        not isinstance(results, dict)
        or set(results) != set(SUITES[suite])
        or any(type(v) is not bool for v in results.values())
        or all(results.values()) != (output.code == 0)
    ):
        raise Infrastructure("invalid_verifier_report")
    return {str(k): bool(v) for k, v in results.items()}


CRM_IMAGE = "collectcrm:dev"
IMAGES = (DB_IMAGE, RUNNER, CRM_IMAGE, CHECK)


def pin(docker: Docker) -> dict[str, str]:
    images = {}
    for name in IMAGES:
        identity = docker.command("image", "inspect", "--format", "{{.Id}}", name).stdout.strip()
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", identity):
            raise Infrastructure("image_unavailable")
        images[name] = identity
    return images


def execute(
    docker: Docker,
    source: Path,
    suite: str,
    images: dict[str, str] | None = None,
    *,
    delivery: ReportScope | None = None,
    readings: list[Reading] | None = None,
) -> Output:
    pinned = images or {k: k for k in IMAGES}
    mount = ("--mount", f"type=bind,source={source.resolve()},target=/app/sample_crm,readonly")
    if suite == "timeout_probe":
        docker.restricted(
            "probe",
            RUNNER,
            network=False,
            options=("-d", *mount),
            command=("python", "-I", "-c", "import time; time.sleep(300)"),
        )
        name = docker.network + "-probe"
        if (
            docker.command("inspect", "--format", "{{.State.Running}}", name).stdout.strip()
            != "true"
        ):
            raise Infrastructure("timeout_probe_not_running")
        if docker.deadline - time.monotonic() < 0.5:
            raise Infrastructure("probe_startup_slow")
        docker.probe_running = True
        return docker.command("wait", name)
    if suite == "isolation":
        code = PROBE
        return docker.restricted(
            "probe",
            RUNNER,
            network=False,
            options=mount,
            command=("python", "-I", "-c", code),
            strict=False,
        )
    docker.command(
        "network",
        "create",
        "--internal",
        "--opt",
        "com.docker.network.bridge.gateway_mode_ipv4=isolated",
        "--label",
        docker.label,
        docker.network,
    )
    owner, api, diagnostic, key = (secrets.token_hex(32) for _ in range(4))
    store = docker.network + "-store"
    docker.command(
        "run",
        "--pull=never",
        "-d",
        "--name",
        store,
        "--label",
        docker.label,
        "--network",
        docker.network,
        "--network-alias",
        "store",
        "--memory=512m",
        "--cpus=1",
        "--pids-limit=128",
        "--tmpfs",
        "/var/lib/postgresql/data:rw,size=256m",
        "--log-driver=none",
        "-e",
        "POSTGRES_USER=crm_owner",
        "-e",
        "POSTGRES_DB=collectcrm",
        "-e",
        "POSTGRES_PASSWORD",
        pinned[DB_IMAGE],
        env={"POSTGRES_PASSWORD": owner},
    )
    while docker.command(
        "exec",
        store,
        "pg_isready",
        "-h",
        "127.0.0.1",
        "-U",
        "crm_owner",
        "-d",
        "collectcrm",
        strict=False,
    ).code:
        time.sleep(0.25)
    common = {"CRM_HOST": "store", "CRM_PORT": "5432"}
    for job in ("migrate", "seed"):
        docker.restricted(
            job,
            pinned[CRM_IMAGE],
            network=True,
            env=common
            | {
                "CRM_OWNER_PASSWORD": owner,
                "CRM_API_PASSWORD": api,
                "CRM_DIAGNOSTIC_PASSWORD": diagnostic,
            },
            command=("python", "-m", "sample_crm.collection_crm", job),
        )
    docker.restricted(
        "candidate",
        pinned[RUNNER],
        network=True,
        options=("-d", "--network-alias", "candidate", *mount),
        env=common | {"CRM_API_PASSWORD": api, "CRM_API_KEY": key},
    )
    output = docker.restricted(
        "verifier",
        pinned[CHECK],
        network=True,
        env={"CRM_API_KEY": key},
        command=(suite,),
        strict=False,
    )
    if delivery and output.code in {0, 1}:
        if not images or readings is None or suite not in {"collection_dashboard", "date_boundary"}:
            raise Infrastructure("invalid_delivery_probe")
        readings.append(observe(docker, pinned[RUNNER], key, delivery))
    return output
