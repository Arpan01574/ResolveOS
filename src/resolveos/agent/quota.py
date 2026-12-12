"""Host-wide Groq accounting. Stores no content, credentials, identities or decisions."""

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

from .routing import GUARD, MODELS, REPAIR_FLOORS, SECONDARY, Options, Resolution, Task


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
            db.execute("""CREATE TEMP VIEW rolling_calls AS
                SELECT c.id,c.model,c.created,
                coalesce(a.input_units+a.output_units,c.tokens) AS tokens
                FROM calls c LEFT JOIN metering_audit a ON a.source='calls'
                AND a.ref=c.id AND a.model=c.model AND a.prior_units=c.tokens
                AND a.stamp=c.created AND c.status=400 AND c.outcome='json_validate_failed'
                AND c.inputs IS NULL AND c.outputs IS NULL AND a.held_units=0""")
        else:
            db.execute("CREATE TEMP VIEW rolling_prior AS SELECT * FROM prior")
            db.execute("CREATE TEMP VIEW rolling_calls AS SELECT * FROM calls")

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
        if (
            checks == ["validated", "verification_disagreement"]
            and rows[0]["model"] == GUARD
            and rows[0]["task"] == "screen"
            and rows[0]["outcome"] == "validated"
        ):
            return "passed"
        return "incomplete"

    def require_review_check(self, db: sqlite3.Connection, org: UUID) -> None:
        campaign = self.options.repair_campaign
        if not campaign or self.review_status(db, org, campaign) != "passed":
            raise Blocked("review_check_required")

    def inspect_campaign(self, db: sqlite3.Connection) -> None:
        """Evaluate the existing policy in a caller-owned SQLite read transaction."""
        if not self.options.campaign:
            raise Blocked("campaign_required")
        self._campaign(db, engineering=False)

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
    ) -> dict[Task, int]:
        cfg = self.options
        if not cfg.campaign:
            if engineering:
                raise Blocked("campaign_required")
            return {}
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
        if protected and (task is not None or metadata):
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
        if stop is not None:
            if sum(used.values()) + probes >= stop:
                raise Blocked("recovery_limit")
            if task is not None or metadata:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS recovery_limits(campaign TEXT PRIMARY KEY,stop INTEGER NOT NULL)"
                )
                db.execute(
                    "INSERT OR REPLACE INTO recovery_limits VALUES(?,?)", (cfg.campaign, stop)
                )
        calls_left = calls - sum(used.values()) - probes
        tokens_left = tokens - sum(row[2] for row in rows)
        if calls_left <= 0 or tokens_left < max(needed, 1):
            raise Blocked("campaign_exhausted")
        if extra and (extra[0] > calls_left or extra[1] > tokens_left):
            raise Blocked("campaign_allocation")
        # A fresh repair needs room for the full path even if another run used slots.
        pending = {
            k: max(0, n - used.get(k, 0), REPAIR_FLOORS.get(k, 0) if starting else 0)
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
            for category, n in REPAIR_FLOORS.items():
                consumed = spent.get(category, 0) + int(engineering and task == category)
                pending[category] = max(pending.get(category, 0), n - consumed)
        reserved = sum(
            n * MODELS[cfg.targets(k)[0]].quota[2] if k != Task.SCREEN else n * 512
            for k, n in pending.items()
        )
        if (
            sum(pending.values()) + int(task is not None or metadata) > calls_left
            or reserved + needed > tokens_left
        ):
            raise Blocked("campaign_allocation")
        if task is not None or metadata:
            db.execute(
                "INSERT OR REPLACE INTO campaign_policy VALUES(?,?,?,?)",
                (cfg.campaign, calls, tokens, json.dumps(floors, sort_keys=True)),
            )
        return pending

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
            self._campaign(db, engineering=True, starting=True, metadata=True)
            identity = str(uuid4())
            db.execute(
                "INSERT INTO provider_checks VALUES(?,?,?,?,NULL,'unknown')",
                (identity, self.options.campaign, tag, time()),
            )
            return identity

    def resume_check(self, run: UUID) -> None:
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
        """Full engineering preflight, including all models and any additional planned work."""
        return self._preflight(starting, run, readonly, intake, shared_daily, verifier=False)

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
    ) -> dict[str, int]:
        """Check campaign headroom first. Only the verifier has a separate model scope."""
        cfg = self.options
        with self.snapshot() if readonly else self.transaction() as db:
            if (
                run
                and db.execute(
                    "SELECT 1 FROM calls WHERE resolution=? AND campaign IS NOT ?",
                    (str(run), cfg.campaign),
                ).fetchone()
            ):
                raise Blocked("campaign_changed")
            pending = self._campaign(db, engineering=True, starting=starting)
            if not starting:
                return {}
            if intake:
                if any(n < 0 for n in intake.values()):
                    raise Blocked("campaign_allocation")
                for kind, n in intake.items():
                    pending[kind] = pending.get(kind, 0) + n
                # Only a read. No tickets are issued by preflight.
                cost = sum(
                    n * (512 if k == Task.SCREEN else MODELS[cfg.targets(k)[0]].quota[2])
                    for k, n in pending.items()
                )
                self._campaign(
                    db,
                    engineering=True,
                    starting=True,
                    needed=0,
                    extra=(sum(pending.values()), cost),
                )
            # Other approved work on the same ledger affects daily availability
            # without creating fictional charges against this campaign.
            for kind, n in (shared_daily or {}).items():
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
                demand = {model: demand[model] for model in (GUARD, SECONDARY)}
            now = time()
            tokens = 0
            shortages: dict[str, DailyShortfall] = {}
            for model, n in demand.items():
                if not n:
                    continue
                rpm, rpd, tpm, tpd = cfg.quota(model)
                size = 512 if model == cfg.targets(Task.SCREEN)[0] else MODELS[model].quota[2]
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
                state = db.execute("SELECT * FROM state WHERE model=?", (model,)).fetchone()
                if state:
                    if state["cooldown"] > now:
                        raise Blocked("circuit_open", state["cooldown"] - now)
                    for key, amount in (("requests", n), ("tokens", size)):
                        reset = state["reset_" + key]
                        if reset and reset > now and state["remaining_" + key] < amount:
                            raise Blocked("provider_limit", reset - now)
                minute = [r for r in recent if r["created"] > now - 60]
                if len(minute) >= rpm or sum(r["tokens"] for r in minute) + size > tpm:
                    raise Blocked("minute_exhausted", min(r["created"] for r in minute) + 60 - now)
            if shortages:
                raise DailyExhausted(shortages, now)
            if cfg.calls < 10 or cfg.tools < 8 or cfg.scans < 48 or cfg.assessments < 8:
                raise Blocked("repair_budget")
            return {"requests": sum(demand.values()), "reserved_tokens": tokens}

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
    ) -> Ticket:
        cfg = self.options
        rpm, rpd, tpm, tpd = cfg.quota(model)
        needed = inputs + outputs
        if inputs <= 0 or outputs <= 0 or needed > tpm:
            raise Blocked("request_too_large")
        with self.transaction() as db:
            now = time()
            if (
                r.engineering
                and db.execute(
                    "SELECT 1 FROM calls WHERE resolution=? AND campaign IS NOT ?",
                    (str(r.id), cfg.campaign),
                ).fetchone()
            ):
                raise Blocked("campaign_changed")
            pending = self._campaign(
                db, engineering=r.engineering, task=task, needed=needed, resolution=r.id
            )
            runs = db.execute(
                """SELECT task,attempt,reserved_input,reserved_output,correlation FROM calls
                WHERE resolution=? ORDER BY rowid""",
                (str(r.id),),
            ).fetchall()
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
            db.execute("INSERT OR IGNORE INTO state(model) VALUES (?)", (model,))
            state = db.execute("SELECT * FROM state WHERE model=?", (model,)).fetchone()
            if state["cooldown"] > now:
                raise Blocked("circuit_open", state["cooldown"] - now)
            for key, amount in (("tokens", needed), ("requests", 1)):
                reset = state["reset_" + key]
                if reset and reset > now and state["remaining_" + key] < amount:
                    raise Blocked("provider_limit", reset - now)
            rows = db.execute(
                "SELECT created,tokens FROM rolling_calls WHERE model=? AND created>? ORDER BY created",
                (model, now - 86400),
            ).fetchall()
            prior_requests, prior_tokens = db.execute(
                "SELECT coalesce(sum(requests),0),coalesce(sum(tokens),0) FROM rolling_prior WHERE model=? AND expires>?",
                (model, now),
            ).fetchone()
            day = prior_tokens + sum(row["tokens"] for row in rows)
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
            size = 512 if model == cfg.targets(Task.SCREEN)[0] else MODELS[model].quota[2]
            if len(rows) + prior_requests + held >= rpd or day + needed + held * size > tpd:
                raise Blocked("daily_exhausted")
            minute = [row for row in rows if row["created"] > now - 60]
            if len(minute) >= rpm or sum(row["tokens"] for row in minute) + needed > tpm:
                raise Blocked("minute_exhausted", minute[0]["created"] + 60 - now)
            ticket = Ticket(str(uuid4()), model, tpd - day - needed, needed)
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
