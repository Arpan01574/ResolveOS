"""Host-wide Groq accounting. Stores no content, credentials, identities or decisions."""

import hashlib
import json
import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import ceil
from time import time
from uuid import UUID, uuid4, uuid5

from .routing import (
    DECISION_PLAN,
    GUARD,
    MODELS,
    PRIMARY,
    RECOVERY_PLAN,
    REPAIR_FLOORS,
    ROUTINE,
    SAFETY,
    SECONDARY,
    SOURCE_PLAN,
    Options,
    Resolution,
    Task,
)


def planning_units(model: str) -> int:
    """Conservative forward envelope. Actual tickets always use the serialized request."""
    return 512 if model == GUARD else MODELS[model].quota[2]


def duration(value: str, default: float) -> float:
    pieces = re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", value)
    if not pieces or "".join(n + unit for n, unit in pieces) != value:
        return default
    return sum(
        float(n) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}[u] for n, u in pieces
    )


def retry_after(value: str, now: float) -> float:
    try:
        delay = (
            float(value)
            if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value)
            else parsedate_to_datetime(value).timestamp() - now
        )
        return max(0, delay)
    except (ValueError, TypeError, OverflowError):
        return 60


@dataclass(frozen=True)
class DailyShortfall:
    requests_left: int
    requests_needed: int
    units_left: int
    units_needed: int
    eligible_utc: datetime | None


def _shortfall(
    rpd: int,
    tpd: int,
    requests: int,
    units: int,
    prior: list[sqlite3.Row],
    recent: list[sqlite3.Row],
) -> DailyShortfall | None:
    # Imported charges expire at the recorded instant. Local charges roll off
    # individually after 24 hours. Never change the charged units for this estimate.
    events = [(r["expires"], r["requests"], r["tokens"]) for r in prior]
    events.extend((r["created"] + 86400, 1, r["tokens"]) for r in recent)
    left = rpd - sum(n for _, n, _ in events)
    balance = tpd - sum(t for _, _, t in events)
    if left >= requests and balance >= units:
        return None
    original = max(0, left), max(0, balance)
    eligible = None
    for instant, count, tokens in sorted(events):
        left += count
        balance += tokens
        if left >= requests and balance >= units:
            eligible = datetime.fromtimestamp(ceil(instant), UTC)
            break
    return DailyShortfall(original[0], requests, original[1], units, eligible)


class Blocked(Exception):
    def __init__(self, code: str, delay: float = 0):
        super().__init__(code)
        self.code = code
        self.delay = delay


class DailyExhausted(Blocked):
    """Operator diagnostics only. The next local window is not a provider reset."""

    def __init__(self, models: dict[str, DailyShortfall], now: float):
        self.models = models
        dates = [row.eligible_utc for row in models.values() if row.eligible_utc is not None]
        self.eligible_utc = max(dates) if len(dates) == len(models) else None
        super().__init__(
            "daily_exhausted", ceil(self.eligible_utc.timestamp() - now) if self.eligible_utc else 0
        )


@dataclass(frozen=True)
class Ticket:
    id: str
    model: str
    remaining: int
    estimate: int


class Ledger:
    """A single local disk shared by all workers using one Groq organization."""

    def __init__(self, options: Options):
        self.options = options

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        path = self.options.ledger
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, timeout=3)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""CREATE TABLE IF NOT EXISTS prior(
                    reference TEXT PRIMARY KEY, model TEXT, expires REAL,
                    requests INTEGER CHECK(requests>=0), tokens INTEGER CHECK(tokens>=0))""")
                db.execute("""CREATE TABLE IF NOT EXISTS calls(
                    id TEXT PRIMARY KEY, campaign TEXT, resolution TEXT, correlation TEXT,
                    model TEXT, task TEXT, route TEXT, created REAL,
                    reserved_input INTEGER,reserved_output INTEGER, tokens INTEGER,
                    attempt INTEGER,fallback INTEGER,outcome TEXT DEFAULT 'reserved',
                    inputs INTEGER,outputs INTEGER,reasoning INTEGER,ms REAL,status INTEGER,
                    remaining INTEGER, usd REAL DEFAULT 0)""")
                db.execute("CREATE INDEX IF NOT EXISTS model_time ON calls(model,created)")
                db.execute("CREATE INDEX IF NOT EXISTS resolution_calls ON calls(resolution)")
                db.execute("""CREATE TABLE IF NOT EXISTS campaign_policy(
                    campaign TEXT PRIMARY KEY, requests INTEGER, tokens INTEGER, floors TEXT)""")
                db.execute("""CREATE TABLE IF NOT EXISTS state(
                    model TEXT PRIMARY KEY,cooldown REAL DEFAULT 0, failures INTEGER DEFAULT 0,
                    remaining_tokens INTEGER,reset_tokens REAL,remaining_requests INTEGER,reset_requests REAL)""")
                db.execute("""CREATE TABLE IF NOT EXISTS prompt_cache_usage(
                    call_id TEXT PRIMARY KEY, model TEXT NOT NULL, stamp REAL NOT NULL,
                    inputs INTEGER NOT NULL, outputs INTEGER NOT NULL,
                    cached INTEGER NOT NULL CHECK(cached > 0 AND cached <= inputs))""")
                self._rolling_views(db)
                yield db
        finally:
            db.close()

    @staticmethod
    def _rolling_views(db: sqlite3.Connection) -> None:
        # The reviewed import is additive. Only rolling charges use its values.
        # Never release a reservation or change a campaign's original charges.
        reconciled = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='metering_audit'"
        ).fetchone()
        if reconciled:
            db.execute("""CREATE TEMP VIEW rolling_prior AS
                SELECT p.reference,p.model,p.expires,p.requests,
                coalesce(a.input_units+a.output_units+a.held_units,p.tokens) AS tokens
                FROM prior p LEFT JOIN metering_audit a
                ON a.source='prior' AND a.ref=p.reference AND a.model=p.model
                AND a.prior_units=p.tokens AND a.stamp=p.expires AND a.requests=p.requests""")
            db.execute("""CREATE TEMP VIEW gross_calls AS
                SELECT c.id,c.model,c.created,
                coalesce(a.input_units+a.output_units,c.tokens) AS tokens
                FROM calls c LEFT JOIN metering_audit a ON a.source='calls'
                AND a.ref=c.id AND a.model=c.model AND a.prior_units=c.tokens
                AND a.stamp=c.created AND c.status=400 AND c.outcome='json_validate_failed'
                AND c.inputs IS NULL AND c.outputs IS NULL AND a.held_units=0""")
        else:
            db.execute("CREATE TEMP VIEW rolling_prior AS SELECT * FROM prior")
            db.execute("CREATE TEMP VIEW gross_calls AS SELECT * FROM calls")
        # A cache hit only changes rate-limit consumption. Keep every call, campaign
        # debit, raw token total, reservation and adverse verdict intact.
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='prompt_cache_usage'"
        ).fetchone():
            db.execute("CREATE TEMP VIEW rolling_calls AS SELECT * FROM gross_calls")
            return
        db.execute("""CREATE TEMP VIEW rolling_calls AS
            SELECT g.id,g.model,g.created,g.tokens-coalesce(p.cached,0) AS tokens
            FROM gross_calls g JOIN calls c ON c.id=g.id
            LEFT JOIN prompt_cache_usage p ON p.call_id=c.id AND p.model=c.model
            AND p.stamp=c.created AND p.inputs=c.inputs AND p.outputs=c.outputs
            AND c.status=200 AND c.outcome!='reserved' AND g.tokens=c.inputs+c.outputs
            AND c.tokens=g.tokens AND typeof(p.cached)='integer' AND p.cached BETWEEN 1 AND c.inputs""")

    @contextmanager
    def snapshot(self) -> Iterator[sqlite3.Connection]:
        path = self.options.ledger.resolve(strict=True)
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.3)
        try:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            self._rolling_views(db)
            yield db
        finally:
            db.close()

    @staticmethod
    def local_evidence(
        db: sqlite3.Connection, campaign: str | None, rid: UUID, source: str | None = None
    ) -> bool:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='local_screens'").fetchone():
            return False
        return bool(
            db.execute(
                """SELECT 1 FROM local_screens WHERE campaign IS ? AND resolution=?
            AND (? IS NULL OR source=?) AND outcome='benign' AND windows=completed AND completed>0
            AND score>=0 AND score<threshold AND created<=(SELECT min(created) FROM calls WHERE resolution=?)""",
                (campaign, str(rid), source, source, str(rid)),
            ).fetchone()
        )

    @staticmethod
    def review_status(db: sqlite3.Connection, org: UUID, campaign: str) -> str:
        rid = uuid5(org, campaign + "/independent-evidence-check")
        rows = db.execute(
            "SELECT model,task,outcome,status FROM calls WHERE campaign=? AND resolution=? ORDER BY rowid",
            (campaign, str(rid)),
        ).fetchall()
        if not rows:
            return "not_started"
        checks = [
            r["outcome"]
            for r in rows
            if r["model"] == SECONDARY
            and r["task"] == "verification"
            and r["status"] == 200
            and r["outcome"] in {"validated", "verification_disagreement"}
        ]
        if checks == ["validated", "verification_disagreement"] and (
            (
                rows[0]["model"] == GUARD
                and rows[0]["task"] == "screen"
                and rows[0]["outcome"] == "validated"
            )
            or (
                rows[0]["model"] == SECONDARY
                and Ledger.local_evidence(db, campaign, rid, "synthetic_review")
            )
        ):
            return "passed"
        return "incomplete"

    def engineering_review(self, db: sqlite3.Connection, org: UUID) -> str:
        cfg = self.options
        if link := cfg.repair_link:
            if (
                org != link.organization
                or not db.execute("SELECT 1 FROM sqlite_master WHERE name='repair_pool'").fetchone()
                or not db.execute(
                    "SELECT 1 FROM repair_pool WHERE campaign=? AND resolution=?",
                    (link.previous_campaign, str(link.interrupted)),
                ).fetchone()
            ):
                return "unbound"
            return self.review_status(db, org, link.previous_campaign)
        return self.review_status(db, org, cfg.campaign or "")

    def require_review_check(self, db: sqlite3.Connection, org: UUID) -> None:
        campaign = self.options.repair_campaign
        if not campaign or self.review_status(db, org, campaign) != "passed":
            raise Blocked("review_check_required")

    def require_screening(self) -> None:
        if self.options.guard_backend == "local":
            from .local_guard import require_ready

            try:
                require_ready(90)
            except TimeoutError:
                raise Blocked("local_guard_timeout") from None
            except Exception:
                raise Blocked("local_guard_unavailable") from None

    def inspect_campaign(self, db: sqlite3.Connection) -> dict[str, int]:
        """Evaluate the existing policy in a caller-owned SQLite read transaction."""
        self.require_screening()
        if not self.options.campaign:
            raise Blocked("campaign_required")
        return self.allowance(db)

    def allowance(self, db: sqlite3.Connection) -> dict[str, int]:
        limits: dict[str, int] = {}
        self._campaign(db, engineering=False, limits=limits)
        return limits

    def decision_binding(self) -> str:
        cfg = self.options
        if not cfg.decision_scope or not cfg.campaign or not cfg.repair_campaign:
            raise Blocked("campaign_required")
        return hashlib.sha256(
            json.dumps(
                [
                    cfg.campaign,
                    cfg.repair_campaign,
                    cfg.decision_scope.model_dump(mode="json"),
                    DECISION_PLAN,
                ],
                sort_keys=True,
            ).encode()
        ).hexdigest()

    def _decision_window(
        self,
        db: sqlite3.Connection,
        base: int,
        charged: int,
        task: Task | None,
        needed: int,
        resolution: UUID | None,
        limits: dict[str, int] | None,
    ) -> int:
        """A pre-existing operator grant overlays the immutable policy for one resolution."""
        cfg = self.options
        row = db.execute(
            "SELECT * FROM decision_grants WHERE campaign=?", (cfg.campaign,)
        ).fetchone()
        if (
            not row
            or row["original_cap"] != base
            or row["extension"] != sum(DECISION_PLAN.values()) - 1
            or row["start_debits"] >= base
        ):
            raise Blocked("decision_authorization")
        table = "decision_grants"
        # A second window requires an independent, additive operator record.
        # Retain the original grant and every charge, including invalid answers.
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='decision_followups'"
        ).fetchone():
            follow = db.execute(
                "SELECT * FROM decision_followups WHERE campaign=?", (cfg.campaign,)
            ).fetchone()
            if follow:
                if (
                    not cfg.decision_scope
                    or not row["resolution"]
                    or follow["previous"] != row["resolution"]
                    or str(cfg.decision_scope.interrupted) != row["resolution"]
                    or follow["start_debits"] - row["start_debits"] != follow["extension"]
                    or not 0 < follow["extension"] < sum(DECISION_PLAN.values())
                    or follow["extension"]
                    != db.execute(
                        "SELECT count(*) FROM calls WHERE campaign=? AND resolution=?",
                        (cfg.campaign, row["resolution"]),
                    ).fetchone()[0]
                ):
                    raise Blocked("decision_authorization")
                table = "decision_followups"
                base += int(row["extension"])
                row = follow
        if row["binding"] != self.decision_binding():
            raise Blocked("decision_authorization")
        if row["resolution"] and str(resolution) != row["resolution"]:
            raise Blocked("decision_consumed")
        counts = {
            Task(k): n
            for k, n in db.execute(
                "SELECT task,count(*) FROM calls WHERE campaign=? AND resolution=? GROUP BY task",
                (cfg.campaign, row["resolution"]),
            )
        }
        if charged != row["start_debits"] + sum(counts.values()):
            raise Blocked("campaign_changed")
        remaining = {k: n - counts.get(k, 0) for k, n in cfg.remote_plan(DECISION_PLAN).items()}
        if task is not None:
            if (
                not resolution
                or remaining.get(task, 0) <= 0
                or needed > planning_units(cfg.targets(task)[0])
            ):
                raise Blocked("decision_allocation")
            if not row["resolution"]:
                db.execute(
                    "UPDATE " + table + " SET resolution=? WHERE campaign=? AND resolution IS NULL",
                    (str(resolution), cfg.campaign),
                )
        if limits is not None:
            limits.update(
                stage_requests=sum(remaining.values()),
                stage_units=sum(
                    n * planning_units(cfg.targets(k)[0]) for k, n in remaining.items()
                ),
            )
        return base + int(row["extension"])

    def evidence_binding(self) -> str:
        cfg = self.options
        if not cfg.repair_link or not cfg.repair_link.source_run or not cfg.campaign:
            raise Blocked("repair_link_required")
        return hashlib.sha256(
            json.dumps(
                [
                    cfg.campaign,
                    cfg.repair_link.model_dump(mode="json", exclude={"allocation_run"}),
                    cfg.campaign_calls,
                    cfg.campaign_tokens,
                    cfg.guard_backend,
                    SOURCE_PLAN,
                ],
                sort_keys=True,
            ).encode()
        ).hexdigest()

    def authorize_evidence(self, extension: int) -> None:
        """Trusted operator only. Overlay the exact shortfall without editing historical caps."""
        cfg = self.options
        binding = self.evidence_binding()
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS repair_evidence(
                campaign TEXT PRIMARY KEY, binding TEXT NOT NULL, previous TEXT NOT NULL,
                original_cap INTEGER NOT NULL, extension INTEGER NOT NULL,
                resolution TEXT UNIQUE, approved REAL NOT NULL)""")
            if db.execute(
                "SELECT 1 FROM repair_evidence WHERE campaign=?", (cfg.campaign,)
            ).fetchone():
                raise Blocked("evidence_authorization")
            assert cfg.repair_link
            db.execute(
                "INSERT INTO repair_evidence VALUES(?,?,?,?,?,NULL,?)",
                (
                    cfg.campaign,
                    binding,
                    str(cfg.repair_link.source_run),
                    cfg.campaign_tokens,
                    extension,
                    time(),
                ),
            )
            limits: dict[str, int] = {}
            remaining = self._campaign(db, engineering=True, starting=True, limits=limits)
            needed = sum(planning_units(cfg.targets(k)[0]) * n for k, n in remaining.items())
            if (
                extension < 0
                or cfg.campaign_tokens + extension > 450000
                or (extension and limits["reservation_left"] != needed)
            ):
                raise Blocked("evidence_authorization")

    def authorize_reproduction(self, extension: int) -> None:
        """Grant the exact missing reservation for one successor after exhausted discovery."""
        cfg = self.options
        link = cfg.repair_link
        if not link or not link.allocation_run or not 0 < extension <= 40000:
            raise Blocked("evidence_authorization")
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS reproduction_grants(
                campaign TEXT PRIMARY KEY, previous TEXT UNIQUE, binding TEXT, extension INTEGER,
                resolution TEXT UNIQUE, approved REAL)""")
            if db.execute(
                "SELECT 1 FROM reproduction_grants WHERE campaign=?", (cfg.campaign,)
            ).fetchone():
                raise Blocked("evidence_authorization")
            db.execute(
                "INSERT INTO reproduction_grants VALUES(?,?,?,?,NULL,?)",
                (
                    cfg.campaign,
                    str(link.allocation_run),
                    self.evidence_binding(),
                    extension,
                    time(),
                ),
            )
            limits: dict[str, int] = {}
            future = self._campaign(db, engineering=True, starting=True, limits=limits)
            if (
                sum(n * planning_units(cfg.targets(k)[0]) for k, n in future.items())
                != limits["reservation_left"]
            ):
                raise Blocked("evidence_authorization")

    def _source_owner(
        self,
        db: sqlite3.Connection,
        previous: UUID,
        owner: str | None,
        resolution: UUID | None,
        starting: bool,
        claim: bool,
    ) -> str | None:
        """Keep the original pool immutable. Bind at most one follow-up on first debit."""
        campaign = self.options.campaign
        if (
            owner != str(previous)
            or not db.execute(
                "SELECT 1 FROM calls WHERE campaign=? AND resolution=?", (campaign, owner)
            ).fetchone()
        ):
            raise Blocked("campaign_allocation")
        link = self.options.repair_link
        table = "repair_followups"
        if link and link.source_checkpoint:
            if (
                not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='repair_followups'"
                ).fetchone()
                or not db.execute(
                    "SELECT 1 FROM repair_followups WHERE campaign=? AND previous=? AND resolution=?",
                    (campaign, owner, str(link.source_checkpoint)),
                ).fetchone()
            ):
                raise Blocked("campaign_allocation")
            previous = link.source_checkpoint
            owner = str(previous)
            table = "repair_checkpoints"
            if link.source_run:
                if (
                    not db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='repair_checkpoints'"
                    ).fetchone()
                    or not db.execute(
                        "SELECT 1 FROM repair_checkpoints WHERE campaign=? AND previous=? AND resolution=?",
                        (campaign, owner, str(link.source_run)),
                    ).fetchone()
                ):
                    raise Blocked("campaign_allocation")
                if resolution in {
                    link.interrupted,
                    link.source_failure,
                    link.source_checkpoint,
                    link.source_run,
                }:
                    raise Blocked("campaign_allocation")
                grants = "reproduction_grants" if link.allocation_run else "repair_evidence"
                if link.allocation_run and resolution == link.allocation_run:
                    raise Blocked("evidence_consumed")
                row = db.execute(
                    f"SELECT resolution FROM {grants} WHERE campaign=?", (campaign,)
                ).fetchone()
                if not row or (row[0] and (starting or (resolution and row[0] != str(resolution)))):
                    raise Blocked("evidence_consumed")
                if row[0] or not claim:
                    return str(row[0]) if row[0] else None
                if (
                    not resolution
                    or db.execute(
                        f"UPDATE {grants} SET resolution=? WHERE campaign=? AND resolution IS NULL",
                        (str(resolution), campaign),
                    ).rowcount
                    != 1
                ):
                    raise Blocked("evidence_consumed")
                return str(resolution)
        if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (table,)).fetchone():
            row = db.execute(
                f"SELECT previous,resolution FROM {table} WHERE campaign=?", (campaign,)
            ).fetchone()
            if row:
                if starting or row[0] != owner or (resolution and row[1] != str(resolution)):
                    raise Blocked("campaign_allocation")
                return str(row[1])
        if resolution == previous or (
            link
            and resolution in {link.source_failure, link.interrupted}
            and resolution is not None
        ):
            raise Blocked("campaign_allocation")
        if not claim:
            return None
        if not resolution:
            raise Blocked("campaign_allocation")
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {table}("
            "campaign TEXT PRIMARY KEY,previous TEXT NOT NULL,resolution TEXT NOT NULL UNIQUE)"
        )
        db.execute(f"INSERT INTO {table} VALUES(?,?,?)", (campaign, owner, str(resolution)))
        return str(resolution)

    def _campaign(
        self,
        db: sqlite3.Connection,
        *,
        engineering: bool,
        task: Task | None = None,
        needed: int = 0,
        starting: bool = False,
        metadata: bool = False,
        resolution: UUID | None = None,
        extra: tuple[int, int] | None = None,
        limits: dict[str, int] | None = None,
    ) -> dict[Task, int]:
        cfg = self.options
        if not cfg.campaign:
            if engineering:
                raise Blocked("campaign_required")
            return {}
        if cfg.repair_link and (
            (task is not None and not engineering)
            or self.engineering_review(db, cfg.repair_link.organization) != "passed"
        ):
            raise Blocked("repair_link_required")
        calls, tokens = cfg.campaign_calls, cfg.campaign_tokens
        floors = dict(cfg.allocations)
        policy = db.execute(
            "SELECT * FROM campaign_policy WHERE campaign=?", (cfg.campaign,)
        ).fetchone()
        if policy:
            calls = min(calls, policy["requests"])
            tokens = min(tokens, policy["tokens"])
            for name, n in json.loads(policy["floors"]).items():
                floors[Task(name)] = max(n, floors.get(Task(name), 0))
        # A protected campaign keeps the fresh engineering floor separate from intake.
        # Persist this on the first charge so a restart cannot silently drop protection.
        protected = cfg.protect_repair
        owner = None
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='repair_pool'").fetchone():
            pool = db.execute(
                "SELECT resolution FROM repair_pool WHERE campaign=?", (cfg.campaign,)
            ).fetchone()
            if pool:
                protected = True
                owner = pool[0]
        source_failure = cfg.repair_link.source_failure if cfg.repair_link else None
        source_run = cfg.repair_link.source_run if cfg.repair_link else None
        extension = 0
        if source_run:
            if (
                not policy
                or not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='repair_evidence'"
                ).fetchone()
            ):
                raise Blocked("evidence_authorization")
            grant = db.execute(
                "SELECT * FROM repair_evidence WHERE campaign=?", (cfg.campaign,)
            ).fetchone()
            if (
                not grant
                or grant["binding"] != self.evidence_binding()
                or grant["previous"] != str(source_run)
                or grant["original_cap"] != tokens
                or grant["extension"] < 0
            ):
                raise Blocked("evidence_authorization")
            extension = grant["extension"]
            assert cfg.repair_link is not None
            if failed := cfg.repair_link.allocation_run:
                if (
                    grant["resolution"] != str(failed)
                    or not db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='reproduction_grants'"
                    ).fetchone()
                ):
                    raise Blocked("evidence_authorization")
                overlay = db.execute(
                    "SELECT * FROM reproduction_grants WHERE campaign=?", (cfg.campaign,)
                ).fetchone()
                if (
                    not overlay
                    or overlay["binding"] != grant["binding"]
                    or overlay["previous"] != str(failed)
                    or not 0 < overlay["extension"] <= 40000
                    or not db.execute(
                        "SELECT 1 FROM calls WHERE resolution=? AND campaign=?",
                        (str(failed), cfg.campaign),
                    ).fetchone()
                    or db.execute(
                        "SELECT 1 FROM calls WHERE resolution=? AND (outcome='reserved' OR task NOT IN (?,?))",
                        (str(failed), Task.SELECT, Task.SAFETY),
                    ).fetchone()
                ):
                    raise Blocked("evidence_authorization")
                extension += overlay["extension"]
        if source_failure:
            # Only an unclaimed, evidence-bound continuation can reauthenticate
            # a changed credential. The catalog consumes a spare request below,
            # never the first inference debit that binds the new resolution.
            if not policy or (metadata and not (source_run and starting and task is None)):
                raise Blocked("campaign_allocation")
            owner = self._source_owner(
                db, source_failure, owner, resolution, starting, task is not None
            )
        elif protected and (task is not None or metadata):
            db.execute(
                "CREATE TABLE IF NOT EXISTS repair_pool(campaign TEXT PRIMARY KEY, resolution TEXT)"
            )
            db.execute("INSERT OR IGNORE INTO repair_pool VALUES(?,NULL)", (cfg.campaign,))
            if engineering and resolution:
                if owner and owner != str(resolution):
                    raise Blocked("campaign_allocation")
                owner = str(resolution)
                db.execute(
                    "UPDATE repair_pool SET resolution=? WHERE campaign=?", (owner, cfg.campaign)
                )
        if engineering or protected:
            for category, n in REPAIR_FLOORS.items():
                floors[category] = max(n, floors.get(category, 0))
        rows = db.execute(
            """SELECT task,count(*),sum(max(tokens,reserved_input+reserved_output))
            FROM calls WHERE campaign=? GROUP BY task""",
            (cfg.campaign,),
        ).fetchall()
        used = {Task(row[0]): row[1] for row in rows}
        # Non-generation provider calls share the request cap, never a model's task slots.
        probes = 0
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='provider_checks'").fetchone():
            probes = db.execute(
                "SELECT count(*) FROM provider_checks WHERE campaign=?", (cfg.campaign,)
            ).fetchone()[0]
        # An additional stop applies to actual debits, without shrinking the previous
        # campaign policy or counting its still-reserved task slots as new spending.
        stop = cfg.recovery_stop
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='recovery_limits'").fetchone():
            recorded = db.execute(
                "SELECT stop FROM recovery_limits WHERE campaign=?", (cfg.campaign,)
            ).fetchone()
            if recorded:
                stop = min(stop or calls, recorded[0])
        charged = sum(used.values()) + probes
        grants = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='decision_grants'"
        ).fetchone()
        if cfg.decision_scope:
            if not grants or not policy or engineering or metadata or protected or stop != calls:
                raise Blocked("decision_authorization")
            calls = stop = self._decision_window(
                db, calls, charged, task, needed, resolution, limits
            )
        elif (
            grants
            and (task is not None or metadata)
            and db.execute(
                "SELECT 1 FROM decision_grants WHERE campaign=?", (cfg.campaign,)
            ).fetchone()
        ):
            raise Blocked("decision_authorization")
        if stop is not None:
            if charged >= stop or (extra and charged + extra[0] > stop):
                raise Blocked("recovery_limit")
            if (task is not None or metadata) and not cfg.decision_scope:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS recovery_limits(campaign TEXT PRIMARY KEY,stop INTEGER NOT NULL)"
                )
                db.execute(
                    "INSERT OR REPLACE INTO recovery_limits VALUES(?,?)", (cfg.campaign, stop)
                )
        calls_left = calls - sum(used.values()) - probes
        tokens_left = tokens + extension - sum(row[2] for row in rows)
        if calls_left <= 0 or tokens_left < max(needed, 1):
            raise Blocked("campaign_exhausted")
        if extra and (extra[0] > calls_left or extra[1] > tokens_left):
            raise Blocked("campaign_allocation")
        # A fresh repair needs room for the full path even if another run used slots.
        pending = {
            k: max(
                0, n - used.get(k, 0), REPAIR_FLOORS.get(k, 0) if starting and not source_run else 0
            )
            for k, n in floors.items()
        }
        if task is not None:
            pending[task] = max(0, pending.get(task, 0) - 1)
        if protected:
            spent = dict(
                db.execute(
                    "SELECT task,count(*) FROM calls WHERE campaign=? AND resolution=? GROUP BY task",
                    (cfg.campaign, owner),
                )
            )
            # Reuse completed discovery. Historical campaign floors still apply above.
            stage = SOURCE_PLAN if source_run else floors if source_failure else REPAIR_FLOORS
            for category, n in stage.items():
                consumed = spent.get(category, 0) + int(engineering and task == category)
                pending[category] = max(pending.get(category, 0), n - consumed)
        # Keep the policy and prior debits intact. Only future hosted work needs tickets.
        if cfg.guard_backend == "local" and pending.get(Task.SCREEN, 0) > cfg.scans:
            raise Blocked("screen_budget")
        pending = cfg.remote_plan(pending)
        reserved = sum(n * planning_units(cfg.targets(k)[0]) for k, n in pending.items())
        if (
            sum(pending.values()) + int(task is not None or metadata) > calls_left
            or reserved + needed > tokens_left
        ):
            raise Blocked("campaign_allocation")
        if (task is not None or metadata) and not cfg.decision_scope:
            db.execute(
                "INSERT OR REPLACE INTO campaign_policy VALUES(?,?,?,?)",
                (cfg.campaign, calls, tokens, json.dumps(floors, sort_keys=True)),
            )
        if limits is not None:
            limits.update(
                requests_left=min(calls, stop or calls) - sum(used.values()) - probes,
                reservation_left=tokens_left,
                request_limit=min(calls, stop or calls),
                reservation_limit=tokens + extension,
            )
        return pending

    def start_local(
        self, r: Resolution, correlation: UUID, scope: str, windows: int, source: str
    ) -> int:
        """Claim CPU windows independently of provider calls, including interrupted attempts."""
        from .local_guard import THRESHOLD, identity

        cfg = self.options
        if cfg.guard_backend != "local" or windows < 1:
            raise Blocked("guard_backend_mismatch")
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS local_screens(
                id INTEGER PRIMARY KEY,campaign TEXT,resolution TEXT,correlation TEXT,
                scope TEXT,source TEXT,profile TEXT,threshold REAL,created REAL,windows INTEGER,completed INTEGER DEFAULT 0,
                tokens INTEGER DEFAULT 0,ms REAL,score REAL,outcome TEXT DEFAULT 'started')""")
            db.execute("CREATE INDEX IF NOT EXISTS local_resolution ON local_screens(resolution)")
            rid = str(r.id)
            if db.execute(
                "SELECT 1 FROM local_screens WHERE resolution=? AND campaign IS NOT ? UNION ALL "
                "SELECT 1 FROM calls WHERE resolution=? AND campaign IS NOT ?",
                (rid, cfg.campaign, rid, cfg.campaign),
            ).fetchone():
                raise Blocked("campaign_changed")
            used = db.execute(
                "SELECT coalesce(sum(windows),0) FROM local_screens WHERE resolution=?", (rid,)
            ).fetchone()[0]
            remote = db.execute(
                "SELECT count(*) FROM calls WHERE resolution=? AND task=?", (rid, Task.SCREEN)
            ).fetchone()[0]
            ceiling = (
                min(cfg.scans, DECISION_PLAN[Task.SCREEN]) if cfg.decision_scope else cfg.scans
            )
            if used + remote + windows > ceiling:
                raise Blocked("screen_budget")
            row = db.execute(
                "INSERT INTO local_screens(campaign,resolution,correlation,scope,source,profile,threshold,created,windows) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    cfg.campaign,
                    rid,
                    str(correlation),
                    scope,
                    source,
                    json.dumps(identity(), sort_keys=True),
                    THRESHOLD,
                    time(),
                    windows,
                ),
            ).lastrowid
            if row is None:
                raise Blocked("accounting_unavailable")
            return row

    def finish_local(
        self, row: int, outcome: str, completed: int, tokens: int, ms: float, score: float | None
    ) -> None:
        with self.transaction() as db:
            if (
                db.execute(
                    """UPDATE local_screens SET outcome=?,completed=?,tokens=?,ms=?,score=?
                WHERE id=? AND outcome='started' AND campaign IS ?""",
                    (outcome, completed, tokens, ms, score, row, self.options.campaign),
                ).rowcount
                != 1
            ):
                raise Blocked("accounting_unavailable")

    def reserve_catalog(self, tag: str) -> str:
        """One manual, non-generative catalog request. Uncertain results stay charged."""
        if not self.options.campaign:
            raise Blocked("campaign_required")
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS provider_checks(
                id TEXT PRIMARY KEY, campaign TEXT NOT NULL, credential_tag TEXT NOT NULL,
                created REAL NOT NULL, status INTEGER, result TEXT NOT NULL,
                UNIQUE(campaign,credential_tag))""")
            if db.execute(
                "SELECT 1 FROM provider_checks WHERE campaign=? AND credential_tag=?",
                (self.options.campaign, tag),
            ).fetchone():
                raise Blocked("already_checked")
            if self.options.repair_link and self.options.repair_link.source_run:
                if not db.execute(
                    "SELECT 1 FROM provider_checks WHERE campaign=? AND status=200 AND result='authenticated'",
                    (self.options.campaign,),
                ).fetchone():
                    raise Blocked("authentication_history_required")
            self._campaign(db, engineering=True, starting=True, metadata=True)
            identity = str(uuid4())
            db.execute(
                "INSERT INTO provider_checks VALUES(?,?,?,?,NULL,'unknown')",
                (identity, self.options.campaign, tag, time()),
            )
            return identity

    def require_unsent(self, run: UUID, action: UUID, *, initial: bool = False) -> None:
        with self.snapshot() as db:
            if db.execute(
                """SELECT 1 FROM calls WHERE correlation=?
                OR (resolution=? AND (? OR outcome='reserved')) LIMIT 1""",
                (str(action), str(run), initial),
            ).fetchone():
                raise Blocked("reconciliation_required")
            self.inspect_campaign(db)

    def require_format_receipt(
        self,
        run: UUID,
        rejected: UUID,
        pending: UUID | None,
        receipt: str,
        model: str,
        task: str,
        outcome: str,
    ) -> None:
        """Exactly one charged rejection and no send on any supplied pending step."""
        with self.snapshot() as db:
            rows = db.execute(
                """SELECT id,campaign,resolution,correlation,model,task,status,outcome,attempt
                   FROM calls WHERE resolution=? OR correlation IN (?,?)""",
                (str(run), str(rejected), str(pending) if pending else None),
            ).fetchall()
            if len(rows) != 1 or tuple(rows[0]) != (
                receipt,
                self.options.campaign,
                str(run),
                str(rejected),
                model,
                task,
                400,
                outcome,
                0,
            ):
                raise Blocked("reconciliation_required")
            self.inspect_campaign(db)

    def check_journal(self, run: UUID, journal: dict[UUID, list[dict[str, object]]]) -> None:
        """Match every charged invocation, including failed calls and empty steps."""
        if not journal or len(journal) > 100:
            raise Blocked("reconciliation_required")
        ids = tuple(map(str, journal))
        expected = []
        for action, calls in journal.items():
            for call in calls:
                if (
                    call.get("resolution") != str(run)
                    or call.get("correlation") != str(action)
                    or not call.get("id")
                    or call.get("outcome") == "reserved"
                ):
                    raise Blocked("reconciliation_required")
                expected.append(
                    (
                        call["id"],
                        self.options.campaign,
                        str(run),
                        str(action),
                        call.get("model"),
                        call.get("task"),
                        call.get("status"),
                        call.get("outcome"),
                        call.get("attempt"),
                    )
                )
        with self.snapshot() as db:
            marks = ",".join("?" for _ in ids)
            actual = db.execute(
                "SELECT id,campaign,resolution,correlation,model,task,status,outcome,attempt "
                f"FROM calls WHERE resolution=? OR correlation IN ({marks}) ORDER BY rowid",
                (str(run), *ids),
            )
            if not expected or [tuple(row) for row in actual] != expected:
                raise Blocked("reconciliation_required")
            self.inspect_campaign(db)

    def resume_check(self, run: UUID) -> None:
        self.require_screening()
        with self.transaction() as db:
            if (
                not self.options.campaign
                or db.execute(
                    "SELECT 1 FROM calls WHERE resolution=? AND campaign IS NOT ?",
                    (str(run), self.options.campaign),
                ).fetchone()
            ):
                raise Blocked("campaign_changed")
            self._campaign(db, engineering=False)

    def preflight(
        self,
        *,
        starting: bool = True,
        run: UUID | None = None,
        readonly: bool = False,
        intake: dict[Task, int] | None = None,
        shared_daily: dict[Task, int] | None = None,
    ) -> dict[str, int]:
        """Check campaign floors and provider demand for the admitted work."""
        return self._preflight(starting, run, readonly, intake, shared_daily, verifier=False)

    def recovery_preflight(
        self, org: UUID, interrupted: UUID, *, transport: bool = False
    ) -> dict[str, int]:
        """Check remaining lookup work plus a fresh repair without repeating verifier controls."""
        cfg = self.options
        if not cfg.recovery_stop or not cfg.repair_campaign:
            raise Blocked("campaign_required")
        with self.snapshot() as db:
            self.require_review_check(db, org)
            rows = db.execute(
                "SELECT campaign,task,model,outcome,status,route,attempt FROM calls "
                "WHERE resolution=? ORDER BY rowid",
                (str(interrupted),),
            ).fetchall()
            if cfg.decision_scope:
                window = cfg.decision_scope
                invalid_keys = bool(
                    rows
                    and rows[-1]["task"] == Task.VERIFY
                    and rows[-1]["model"] == SECONDARY
                    and rows[-1]["outcome"] == "invented_citation"
                )
                if (
                    not transport
                    or org != window.organization
                    or interrupted != window.interrupted
                    or not rows
                    or any(
                        r["campaign"] != cfg.campaign
                        or r["outcome"]
                        != (
                            "invented_citation"
                            if invalid_keys and i == len(rows) - 1
                            else "validated"
                        )
                        or r["status"] != 200
                        or r["attempt"] != 0
                        for i, r in enumerate(rows)
                    )
                    or (
                        invalid_keys
                        and (
                            [r["task"] for r in rows if r["task"] != Task.SCREEN]
                            != [Task.REASON, Task.VERIFY]
                            or not db.execute(
                                "SELECT 1 FROM decision_grants WHERE campaign=? AND resolution=?",
                                (cfg.campaign, str(interrupted)),
                            ).fetchone()
                        )
                    )
                    or (
                        not invalid_keys
                        and [r["task"] for r in rows if r["task"] != Task.SCREEN][:3]
                        != [Task.REASON, Task.VERIFY, Task.SAFETY]
                    )
                ):
                    raise Blocked("recovery_receipt")
                return self._paired_preflight(db, dict(DECISION_PLAN))
            resumed_envelope = False
            screened_lookup = False
            if transport:
                if not rows or any(
                    row["campaign"] != cfg.campaign or row["attempt"] != 0 for row in rows
                ):
                    raise Blocked("recovery_receipt")
                required = [
                    (Task.SELECT, ROUTINE, "validated", 200, "rechecked_lookup"),
                    (Task.SAFETY, SAFETY, "validated", 200, "high_impact"),
                    (Task.REASON, PRIMARY, "json_validate_failed", 400, "synthesize_observation"),
                ]
                # A failed transport followed by local size refusal consumed part of
                # this same plan. Preserve those debits and the complete repair floor.
                resumed_envelope = rows[-1]["route"] == "prior_failure"
                if resumed_envelope:
                    required = [
                        required[0],
                        (Task.REASON, PRIMARY, "json_validate_failed", 400, "prior_failure"),
                    ]
                screened_lookup = tuple(rows[-1])[1:6] == (
                    Task.SCREEN,
                    GUARD,
                    "rate_limit",
                    429,
                    "observation",
                )
                if screened_lookup:
                    # Resume from a successful search. Screen every source again.
                    required = required[:1]
                if (
                    (not screened_lookup and rows[-1]["status"] != 400)
                    or [tuple(r)[1:6] for r in rows if r["task"] != Task.SCREEN] != required
                    or not (
                        any(r["task"] == Task.SCREEN for r in rows)
                        or self.local_evidence(db, cfg.campaign, interrupted)
                    )
                    or any(
                        tuple(r)[1:5] != (Task.SCREEN, GUARD, "validated", 200)
                        for r in (rows[:-1] if screened_lookup else rows)
                        if r["task"] == Task.SCREEN
                    )
                ):
                    raise Blocked("recovery_receipt")
            # Only the initial read-only selection may be retried. Never infer a
            # successful decision or release a previous charge from a failed lookup.
            if not transport and (
                not rows
                or any(row["campaign"] != cfg.campaign or row["status"] != 200 for row in rows)
                or rows[-1]["route"] != "rechecked_lookup"
                or rows[-1]["attempt"] != 0
                or tuple(rows[-1])[1:4] != (Task.SELECT, ROUTINE, "ambiguous_classification")
                or any(tuple(row)[1:4] != (Task.SCREEN, GUARD, "validated") for row in rows[:-1])
            ):
                raise Blocked("recovery_receipt")
            remaining = dict(RECOVERY_PLAN)
            for row in [] if transport and not resumed_envelope else rows:
                task = Task(row["task"])
                if remaining[task] <= 0:
                    raise Blocked("recovery_limit")
                remaining[task] -= 1
            if screened_lookup:
                remaining = {
                    Task.SCREEN: 13,
                    Task.REASON: 1,
                    Task.SUMMARY: 1,
                    Task.VERIFY: 2,
                    Task.SAFETY: 1,
                }
            return self._paired_preflight(db, remaining, include_floors=screened_lookup)

    def _paired_preflight(
        self, db: sqlite3.Connection, remaining: dict[Task, int], *, include_floors: bool = True
    ) -> dict[str, int]:
        cfg = self.options
        self.require_screening()
        remaining = cfg.remote_plan(remaining)
        if include_floors:
            pending = self._campaign(db, engineering=False)
            footprint = {
                k: max(remaining.get(k, 0), pending.get(k, 0))
                for k in remaining.keys() | pending.keys()
            }
            self._campaign(
                db,
                engineering=False,
                extra=(
                    sum(footprint.values()),
                    sum(n * planning_units(cfg.targets(k)[0]) for k, n in footprint.items()),
                ),
            )
        units = sum(n * planning_units(cfg.targets(k)[0]) for k, n in remaining.items())
        self._campaign(db, engineering=False, extra=(sum(remaining.values()), units))
        repair = cfg.model_copy(
            update={
                "campaign": cfg.repair_campaign,
                "decision_scope": None,
                "protect_repair": True,
                "recovery_stop": None,
                "repair_campaign": None,
            }
        )
        if (
            cfg.decision_scope
            and db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='decision_followups'"
            ).fetchone()
        ):
            grant = db.execute(
                "SELECT * FROM decision_followups WHERE campaign=? AND binding=?",
                (cfg.campaign, self.decision_binding()),
            ).fetchone()
            if grant and "admission" in grant.keys() and grant["admission"] == "decision_only":
                # Only the current provider-header window is staged. Never
                # reduce shared rolling demand or the future campaign floors.
                Ledger(repair)._preflight(
                    True, None, True, None, remaining, verifier=False, decision_headers=True
                )
                return {
                    "requests": sum(remaining.values()),
                    "reserved_tokens": units,
                    "specialist_recheck": 1,
                }
        return Ledger(repair).preflight(readonly=True, shared_daily=remaining)

    def review_preflight(self, shared_daily: dict[Task, int]) -> dict[str, int]:
        """Only for the two synthetic controls. No engineering or investigation authorization."""
        if not self.options.protect_repair:
            raise Blocked("repair_budget")
        return self._preflight(
            True, None, True, {Task.SCREEN: 1, Task.VERIFY: 3}, shared_daily, verifier=True
        )

    def _preflight(
        self,
        starting: bool,
        run: UUID | None,
        readonly: bool,
        intake: dict[Task, int] | None,
        shared_daily: dict[Task, int] | None,
        *,
        verifier: bool,
        decision_headers: bool = False,
    ) -> dict[str, int]:
        """Check campaign headroom first. Only the verifier has a separate model scope."""
        cfg = self.options
        self.require_screening()
        if (
            cfg.guard_backend == "local"
            and max((intake or {}).get(Task.SCREEN, 0), (shared_daily or {}).get(Task.SCREEN, 0))
            > cfg.scans
        ):
            raise Blocked("screen_budget")
        with self.snapshot() if readonly else self.transaction() as db:
            if (
                run
                and db.execute(
                    "SELECT 1 FROM calls WHERE resolution=? AND campaign IS NOT ?",
                    (str(run), cfg.campaign),
                ).fetchone()
            ):
                raise Blocked("campaign_changed")
            pending = self._campaign(db, engineering=True, starting=starting, resolution=run)
            if not starting:
                return {}
            # The evidence grant preserves the full campaign allocation above. The
            # fresh workspace first needs a decision and a protected reproduction.
            # Admit later actions against their serialized inputs, not a guessed day.
            if (
                cfg.repair_link
                and cfg.repair_link.source_run
                and cfg.guard_backend == "local"
                and not (intake or shared_daily or verifier)
            ):
                pending = {Task.SELECT: 1, Task.SAFETY: 1}
            if intake:
                if any(n < 0 for n in intake.values()):
                    raise Blocked("campaign_allocation")
                for kind, n in cfg.remote_plan(intake).items():
                    pending[kind] = pending.get(kind, 0) + n
                # Only a read. No tickets are issued by preflight.
                cost = sum(n * planning_units(cfg.targets(k)[0]) for k, n in pending.items())
                self._campaign(
                    db,
                    engineering=True,
                    starting=True,
                    needed=0,
                    extra=(sum(pending.values()), cost),
                )
            # Other approved work on the same ledger affects daily availability
            # without creating fictional charges against this campaign.
            for kind, n in cfg.remote_plan(shared_daily or {}).items():
                if n < 0:
                    raise Blocked("campaign_allocation")
                pending[kind] = pending.get(kind, 0) + n
            demand: dict[str, int] = {}
            for task, count in pending.items():
                model = cfg.targets(task)[0]
                demand[model] = demand.get(model, 0) + count
            if verifier:
                # The control pair never calls a proposal model. Reserve full campaign
                # space above, and check shared rolling demand on both participating roles.
                demand = {model: demand[model] for model in (GUARD, SECONDARY) if model in demand}
            now = time()
            tokens = 0
            shortages: dict[str, DailyShortfall] = {}
            for model, n in demand.items():
                if not n:
                    continue
                rpm, rpd, tpm, tpd = cfg.quota(model)
                size = planning_units(model)
                tokens += n * size
                if tpm < size:
                    raise Blocked("request_too_large")
                prior = db.execute(
                    "SELECT expires,requests,tokens FROM rolling_prior WHERE model=? AND expires>?",
                    (model, now),
                ).fetchall()
                recent = db.execute(
                    "SELECT created,tokens FROM rolling_calls WHERE model=? AND created>?",
                    (model, now - 86400),
                ).fetchall()
                shortage = _shortfall(rpd, tpd, n, n * size, prior, recent)
                if shortage:
                    shortages[model] = shortage
                    continue
                immediate = n
                if decision_headers:
                    if shared_daily != cfg.remote_plan(DECISION_PLAN) or not cfg.protect_repair:
                        raise Blocked("decision_authorization")
                    immediate = sum(
                        count for k, count in shared_daily.items() if cfg.targets(k)[0] == model
                    )
                    if not immediate:
                        continue
                state = db.execute("SELECT * FROM state WHERE model=?", (model,)).fetchone()
                if state:
                    if state["cooldown"] > now:
                        raise Blocked("circuit_open", state["cooldown"] - now)
                    for key, amount in (("requests", immediate), ("tokens", size)):
                        reset = state["reset_" + key]
                        if reset and reset > now and state["remaining_" + key] < amount:
                            raise Blocked("provider_limit", reset - now)
                minute = [r for r in recent if r["created"] > now - 60]
                if len(minute) >= rpm or sum(r["tokens"] for r in minute) + size > tpm:
                    raise Blocked("minute_exhausted", min(r["created"] for r in minute) + 60 - now)
            if shortages:
                raise DailyExhausted(shortages, now)
            if (
                cfg.repair_link
                and cfg.repair_link.source_run
                and cfg.assessments < SOURCE_PLAN[Task.SAFETY]
            ):
                raise Blocked("repair_budget")
            if cfg.calls < 10 or cfg.tools < 8 or cfg.scans < 48 or cfg.assessments < 8:
                raise Blocked("repair_budget")
            return {"requests": sum(demand.values()), "reserved_tokens": tokens}

    def release_stage(self, correlation: UUID) -> None:
        """Release only contingent checks. Issued tickets always stay charged."""
        with self.transaction() as db:
            db.execute("DELETE FROM stage_holds WHERE correlation=?", (str(correlation),))

    def _capacity(
        self, db: sqlite3.Connection, model: str, needed: int, now: float, held: int = 0
    ) -> int:
        rpm, rpd, tpm, tpd = self.options.quota(model)
        if needed > tpm:
            raise Blocked("request_too_large")
        claims = db.execute(
            "SELECT expires,tokens FROM stage_holds WHERE model=?", (model,)
        ).fetchall()
        count, units = len(claims), sum(c["tokens"] for c in claims)
        db.execute("INSERT OR IGNORE INTO state(model) VALUES (?)", (model,))
        state = db.execute("SELECT * FROM state WHERE model=?", (model,)).fetchone()
        if state["cooldown"] > now:
            raise Blocked("circuit_open", state["cooldown"] - now)
        for key, amount in (("tokens", needed + units), ("requests", 1 + count)):
            reset = state["reset_" + key]
            if reset and reset > now and state["remaining_" + key] < amount:
                raise Blocked("provider_limit", reset - now)
        rows = db.execute(
            "SELECT created,tokens FROM rolling_calls WHERE model=? AND created>? ORDER BY created",
            (model, now - 86400),
        ).fetchall()
        prior = db.execute(
            "SELECT expires,requests,tokens FROM rolling_prior WHERE model=? AND expires>?",
            (model, now),
        ).fetchall()
        shortage = _shortfall(
            rpd, tpd, held + 1, needed + held * planning_units(model), prior, rows
        )
        if shortage:
            raise DailyExhausted({model: shortage}, now)
        day = sum(r["tokens"] for r in rows) + sum(r["tokens"] for r in prior)
        if claims and (
            1 + count + held + len(rows) + sum(r["requests"] for r in prior) > rpd
            or day + units + needed + held * planning_units(model) > tpd
            or units + needed > tpm
            or count >= rpm
        ):
            raise Blocked("minute_exhausted", min(c["expires"] for c in claims) - now)
        minute = [r for r in rows if r["created"] > now - 60]
        total = sum(r["tokens"] for r in minute) + units + needed
        for index, row in enumerate(minute):
            if len(minute) - index + count < rpm and total <= tpm:
                break
            total -= row["tokens"]
            if len(minute) - index - 1 + count < rpm and total <= tpm:
                raise Blocked("minute_exhausted", row["created"] + 60 - now)
        return int(tpd - day - needed)

    def reserve(
        self,
        r: Resolution,
        correlation: UUID,
        model: str,
        task: Task,
        route: str,
        inputs: int,
        outputs: int,
        attempt: int = 0,
        fallback: bool = False,
        dependencies: tuple[Task, ...] = (),
    ) -> Ticket:
        cfg = self.options
        if cfg.guard_backend == "local" and (model == GUARD or task == Task.SCREEN):
            raise Blocked("guard_backend_mismatch")
        self.require_screening()
        tpm = cfg.quota(model)[2]
        needed = inputs + outputs
        if cfg.decision_scope:
            if (
                r.decision_scope != cfg.decision_scope
                or r.engineering
                or attempt
                or fallback
                or task not in DECISION_PLAN
                or model != cfg.targets(task)[0]
            ):
                raise Blocked("decision_allocation")
        if inputs <= 0 or outputs <= 0 or needed > tpm:
            raise Blocked("request_too_large")
        with self.transaction() as db:
            now = time()
            if (r.engineering or cfg.decision_scope) and db.execute(
                "SELECT 1 FROM calls WHERE resolution=? AND campaign IS NOT ?",
                (str(r.id), cfg.campaign),
            ).fetchone():
                raise Blocked("campaign_changed")
            limits: dict[str, int] = {}
            pending = self._campaign(
                db,
                engineering=r.engineering,
                task=task,
                needed=needed,
                resolution=r.id,
                limits=limits,
            )
            runs = db.execute(
                """SELECT task,attempt,reserved_input,reserved_output,correlation FROM calls
                WHERE resolution=? ORDER BY rowid""",
                (str(r.id),),
            ).fetchall()
            if cfg.decision_scope and task == Task.REASON:
                expected = (
                    "claim_correction"
                    if any(row["task"] == Task.REASON for row in runs)
                    else "scoped_classification"
                )
                if route != expected:
                    raise Blocked("decision_allocation")
            generative = [row for row in runs if row["task"] not in (Task.SCREEN, Task.SAFETY)]
            step = [row for row in generative if row["correlation"] == str(correlation)]
            if task in (Task.SCREEN, Task.SAFETY):
                cap = cfg.scans if task == Task.SCREEN else cfg.assessments
                if sum(row["task"] == task for row in runs) >= cap:
                    raise Blocked("screen_budget")
            elif (
                len(generative) >= min(cfg.calls, r.calls)
                or (
                    step
                    and (
                        sum(row["reserved_input"] for row in step[1:]) + inputs > r.extra_inputs
                        or sum(row["reserved_output"] for row in step[1:]) + outputs
                        > r.extra_outputs
                    )
                )
                or sum(row["reserved_input"] for row in generative) + inputs > r.inputs
                or sum(row["reserved_output"] for row in generative) + outputs > r.outputs
            ):
                raise Blocked("resolution_exhausted")
            if attempt and sum(row["attempt"] > 0 for row in runs) + r.external_retries >= min(
                cfg.retries, r.retries
            ):
                raise Blocked("retry_budget")
            # All workers share these short-lived promises under BEGIN IMMEDIATE.
            # A check consumes its hold and issues a real ticket atomically.
            db.execute("""CREATE TABLE IF NOT EXISTS stage_holds(
                correlation TEXT, campaign TEXT, model TEXT, tokens INTEGER, expires REAL,
                PRIMARY KEY(correlation,model))""")
            db.execute("DELETE FROM stage_holds WHERE expires<=?", (now,))
            db.execute(
                "DELETE FROM stage_holds WHERE correlation=? AND model=?", (str(correlation), model)
            )
            if cfg.campaign and (
                other := db.execute(
                    "SELECT min(expires) FROM stage_holds WHERE campaign=? AND correlation<>?",
                    (cfg.campaign, str(correlation)),
                ).fetchone()[0]
            ):
                raise Blocked("minute_exhausted", other - now)
            held = 0
            if cfg.recovery_stop:
                held = sum(n for kind, n in REPAIR_FLOORS.items() if cfg.targets(kind)[0] == model)
            elif (
                not r.engineering
                and cfg.campaign
                and db.execute("SELECT 1 FROM sqlite_master WHERE name='repair_pool'").fetchone()
                and db.execute(
                    "SELECT 1 FROM repair_pool WHERE campaign=?", (cfg.campaign,)
                ).fetchone()
            ):
                held = sum(n for kind, n in pending.items() if cfg.targets(kind)[0] == model)
            remaining = self._capacity(db, model, needed, now, held)
            if dependencies:
                if not limits or not set(dependencies) <= {Task.SAFETY, Task.VERIFY}:
                    raise Blocked("campaign_required")
                if (
                    Task.SAFETY in dependencies
                    and sum(row["task"] == Task.SAFETY for row in runs) >= cfg.assessments
                ):
                    raise Blocked("screen_budget")
                if Task.VERIFY in dependencies and len(generative) + 2 > min(cfg.calls, r.calls):
                    raise Blocked("resolution_budget")
                future = dict(pending)
                for check in dependencies:
                    target = cfg.targets(check)[0]
                    future[check] = max(future.get(check, 0), 1)
                    size = planning_units(target)
                    db.execute(
                        "DELETE FROM stage_holds WHERE correlation=? AND model=?",
                        (str(correlation), target),
                    )
                    self._capacity(db, target, size, now)
                    db.execute(
                        "INSERT INTO stage_holds VALUES(?,?,?,?,?)",
                        (str(correlation), cfg.campaign, target, size, now + 300),
                    )
                if (
                    1 + sum(future.values()) > limits["requests_left"]
                    or needed
                    + sum(n * planning_units(cfg.targets(k)[0]) for k, n in future.items())
                    > limits["reservation_left"]
                ):
                    raise Blocked("campaign_allocation")
            ticket = Ticket(str(uuid4()), model, remaining, needed)
            db.execute(
                """INSERT INTO calls(id,campaign,resolution,correlation,model,task,route,created,
                reserved_input,reserved_output,tokens,attempt,fallback,remaining)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    ticket.id,
                    cfg.campaign,
                    str(r.id),
                    str(correlation),
                    model,
                    task,
                    route,
                    now,
                    inputs,
                    outputs,
                    needed,
                    attempt,
                    fallback,
                    ticket.remaining,
                ),
            )
            db.execute(
                """UPDATE state SET remaining_tokens=remaining_tokens-?,
               remaining_requests=remaining_requests-1 WHERE model=?""",
                (needed, model),
            )
            return ticket

    def finish(
        self,
        ticket: Ticket,
        code: str,
        status: int,
        ms: float,
        headers: Mapping[str, str],
        inputs: int | None = None,
        outputs: int | None = None,
        reasoning: int | None = None,
        cached: int | None = None,
    ) -> int:
        actual = inputs + outputs if inputs is not None and outputs is not None else ticket.estimate
        with self.transaction() as db:
            now = time()
            state = db.execute("SELECT * FROM state WHERE model=?", (ticket.model,)).fetchone()
            # Accounting never refunds an unmetered request or an interrupted reservation.
            changed = db.execute(
                """UPDATE calls SET inputs=?,outputs=?,reasoning=?,tokens=?,
                ms=?,status=?,outcome=? WHERE id=? AND outcome='reserved'""",
                (inputs, outputs, reasoning, actual, ms, status, code, ticket.id),
            ).rowcount
            if not changed:
                raise Blocked("duplicate_settlement")
            if (
                status == 200
                and type(inputs) is int
                and type(outputs) is int
                and type(cached) is int
                and 0 < cached <= inputs
            ):
                db.execute(
                    """INSERT INTO prompt_cache_usage(call_id,model,stamp,inputs,outputs,cached)
                    SELECT id,model,created,inputs,outputs,? FROM calls WHERE id=?""",
                    (cached, ticket.id),
                )
            left = (
                self.options.quota(ticket.model)[3]
                - db.execute(
                    "SELECT coalesce(sum(tokens),0) FROM rolling_prior WHERE model=? AND expires>?",
                    (ticket.model, now),
                ).fetchone()[0]
                - db.execute(
                    "SELECT sum(tokens) FROM rolling_calls WHERE model=? AND created>?",
                    (ticket.model, now - 86400),
                ).fetchone()[0]
            )
            db.execute("UPDATE calls SET remaining=? WHERE id=?", (left, ticket.id))
            failures = state["failures"] + 1 if status >= 500 or status == 0 else 0
            delay = (
                retry_after(headers.get("retry-after", ""), now)
                if status == 429 or "retry-after" in headers
                else 0
            )
            if failures >= 3:
                delay = max(delay, 60)
            db.execute(
                "UPDATE state SET failures=?,cooldown=max(cooldown,?) WHERE model=?",
                (failures, now + delay, ticket.model),
            )
            for key, span in (("tokens", 60), ("requests", 86400)):
                remaining = headers.get("x-ratelimit-remaining-" + key, "")
                if remaining.isdigit() and len(remaining) < 12:
                    reset = duration(headers.get("x-ratelimit-reset-" + key, ""), span)
                    db.execute(
                        f"UPDATE state SET remaining_{key}=?,reset_{key}=? WHERE model=?",
                        (int(remaining), now + reset, ticket.model),
                    )
            return int(left)

    def history(self, resolution: UUID) -> list[dict[str, object]]:
        with self.transaction() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM calls WHERE resolution=? ORDER BY created", (str(resolution),)
                )
            ]
