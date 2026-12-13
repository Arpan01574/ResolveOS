"""Local Compose pg_dump and quarantined restore verification for ResolveOS."""

import csv
import hashlib
import json
import os
import re
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any, BinaryIO
from uuid import UUID, uuid4

from resolveos.sandbox.workspace import bounded, safe

OWNER = "resolveos_owner"
SOURCE = "resolveos"


def location(identity: UUID) -> Path:
    cache = Path(".resolve_cache").absolute()
    for part in (*cache.parents, cache):
        safe(part)
    return safe(safe(cache / "backups") / str(identity))


def protect(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True)
    if os.name == "nt":
        row = subprocess.check_output(["whoami", "/user", "/fo", "csv", "/nh"], timeout=10)
        sid = next(csv.reader([row.decode(errors="replace").strip()]))[-1]
        if not re.fullmatch(r"S-[0-9-]+", sid):
            raise ValueError("Cannot identify operator")
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"*{sid}:(OI)(CI)F"],
            check=True,
            capture_output=True,
            timeout=10,
        )


class Cluster:
    def __init__(self, project: str):
        if not re.fullmatch("[a-z0-9][a-z0-9_-]{0,60}", project):
            raise ValueError("Invalid compose scope")
        self.prefix = ["docker", "compose", "-p", project, "exec", "-T", "db"]

    def tool(
        self, *cmd: str, source: BinaryIO | None = None, target: BinaryIO | None = None
    ) -> bytes:
        result = subprocess.run(
            [*self.prefix, *cmd],
            stdin=source or subprocess.DEVNULL,
            stdout=target or subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=180,
        )
        return result.stdout or b""

    def sql(self, db: str, query: str) -> str:
        return (
            self.tool("psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-U", OWNER, "-d", db, "-c", query)
            .decode()
            .strip()
        )

    def schema(self, db: str) -> dict[str, str]:
        version, revision, vector = self.sql(
            db,
            """SELECT current_setting('server_version_num'),
            (SELECT version_num FROM public.alembic_version),
            (SELECT extversion FROM pg_extension WHERE extname='vector')""",
        ).split("|")
        if revision != "0007" or not vector or not version.startswith("17"):
            raise ValueError("Unexpected schema")
        return dict(postgres=version, revision=revision, vector=vector)

    def backup(self) -> dict[str, Any]:
        identity = uuid4()
        folder = location(identity)
        protect(folder)
        start = perf_counter()
        data = folder / "database.dump"
        with data.open("xb") as out:
            self.tool("pg_dump", "--format=custom", "-U", OWNER, SOURCE, target=out)
        with data.open("rb") as archive:
            checksum = hashlib.file_digest(archive, "sha256").hexdigest()
        metadata = dict(
            id=str(identity),
            created=datetime.now(UTC).isoformat(),
            database=SOURCE,
            format="pg_dump custom",
            bytes=data.stat().st_size,
            sha256=checksum,
            commit=subprocess.check_output(["git", "rev-parse", "HEAD"], timeout=10)
            .decode()
            .strip(),
            **self.schema(SOURCE),
            seconds=round(perf_counter() - start, 3),
        )
        (folder / "manifest.json").write_text(json.dumps(metadata), encoding="ascii")
        return metadata

    @contextmanager
    def restore(self, identity: UUID) -> Iterator[dict[str, Any]]:
        """Only a new, server-local database. No restore-over or automatic replay option."""
        folder = location(identity)
        manifest = json.loads(bounded(folder / "manifest.json", 4096))
        data = safe(folder / "database.dump")
        if (
            manifest["id"] != str(identity)
            or manifest["database"] != SOURCE
            or data.stat().st_nlink != 1
        ):
            raise ValueError("Invalid backup")
        name = "resolveos_check_" + uuid4().hex
        with data.open("rb") as archive:
            if (
                os.fstat(archive.fileno()).st_size != manifest["bytes"]
                or hashlib.file_digest(archive, "sha256").hexdigest() != manifest["sha256"]
            ):
                raise ValueError("Backup integrity")
            archive.seek(0)
            start = perf_counter()
            self.sql("postgres", f"CREATE DATABASE {name} TEMPLATE template0 CONNECTION LIMIT 0")
            try:
                self.tool(
                    "pg_restore",
                    "--exit-on-error",
                    "--single-transaction",
                    "-U",
                    OWNER,
                    "-d",
                    name,
                    source=archive,
                )
                elapsed = round(perf_counter() - start, 3)
                schema = self.schema(name)
                if any(manifest[k] != v for k, v in schema.items()):
                    raise ValueError("Schema mismatch")
                acl = self.sql(
                    name,
                    """SELECT
                    has_table_privilege('resolveos_app','issues','INSERT')
                    AND has_table_privilege('resolveos_app','flow_events','SELECT')
                    AND NOT has_column_privilege('resolveos_app','issues','status','UPDATE')
                    AND NOT has_table_privilege('resolveos_app','issue_events','DELETE')
                    AND NOT has_table_privilege('resolveos_app','memberships','INSERT')
                    AND NOT has_schema_privilege('resolveos_app','public','CREATE')""",
                )
                if acl != "t":
                    raise ValueError("Unexpected runtime permissions")
                # Preserve leases and pending state for inspection. Deny writes before admitting readers.
                self.sql(
                    name,
                    """REVOKE ALL ON ALL TABLES IN SCHEMA public, resolve_graph FROM resolveos_app;
                    GRANT SELECT ON ALL TABLES IN SCHEMA public TO resolveos_app""",
                )
                if (
                    self.sql(
                        name,
                        """SELECT EXISTS(SELECT FROM information_schema.column_privileges
                    WHERE grantee='resolveos_app' AND privilege_type<>'SELECT'
                    AND table_schema IN ('public','resolve_graph'))""",
                    )
                    != "f"
                ):
                    raise ValueError("Writable recovery database")
                pending = self.sql(
                    name,
                    """SELECT count(*) FROM flow_jobs
                    WHERE state IN ('RUNNING','PENDING','RETRY','PAUSED')""",
                )
                self.sql("postgres", f"ALTER DATABASE {name} CONNECTION LIMIT 5")
                yield dict(
                    database=name,
                    seconds=elapsed,
                    **schema,
                    restricted=True,
                    review_jobs=int(pending),
                    quarantine="select_only",
                )
            finally:
                self.sql("postgres", f"DROP DATABASE {name}")
