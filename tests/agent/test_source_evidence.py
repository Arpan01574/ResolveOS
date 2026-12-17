"""Accounting and context invariants for a continuation after source discovery."""

import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from resolveos.agent.contracts import Call, Decision
from resolveos.agent.gateway import Config
from resolveos.agent.models import Action
from resolveos.agent.orchestration import engineering_route
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.readiness import diagnostics
from resolveos.agent.routing import SAFETY, SOURCE_PLAN, Options, RepairLink, Task
from resolveos.agent.screening import observations
from resolveos.agent.source_evidence import source_context, validate_source
from resolveos.core.errors import Failure
from resolveos.engineering.index import Inspect, inspect
from resolveos.engineering.intelligence import engineering_input, source_text
from resolveos.memory.contracts import digest
from resolveos.sandbox.workspace import EXPORT


def scoped_options(tmp_path):
    link = RepairLink(
        organization=uuid4(),
        issue=uuid4(),
        interrupted=uuid4(),
        previous_campaign="prior",
        source_failure=uuid4(),
        source_checkpoint=uuid4(),
        source_run=uuid4(),
    )
    return Options(
        campaign="linked_repair_" + link.interrupted.hex,
        ledger=tmp_path / "test.sqlite3",
        repair_link=link,
        guard_backend="local",
        campaign_calls=80,
        campaign_tokens=110000,
        protect_repair=True,
        scans=64,
        assessments=9,
        allocations={Task.SAFETY: 16, Task.VERIFY: 2},
    )


def prepare_source_ledger(tmp_path, monkeypatch, limit=80):
    opt = scoped_options(tmp_path).model_copy(update={"campaign_calls": limit})
    ledger = Ledger(opt)
    link = opt.repair_link
    monkeypatch.setattr(Ledger, "engineering_review", lambda self, db, org: "passed")
    with ledger.transaction() as db:
        db.execute("CREATE TABLE repair_pool(campaign TEXT PRIMARY KEY,resolution TEXT)")
        db.execute("INSERT INTO repair_pool VALUES(?,?)", (opt.campaign, str(link.source_failure)))
        for table, old, new in (
            ("repair_followups", link.source_failure, link.source_checkpoint),
            ("repair_checkpoints", link.source_checkpoint, link.source_run),
        ):
            db.execute(
                f"CREATE TABLE {table}(campaign TEXT PRIMARY KEY, previous TEXT, resolution TEXT)"
            )
            db.execute(f"INSERT INTO {table} VALUES(?,?,?)", (opt.campaign, str(old), str(new)))
        db.execute(
            "INSERT INTO campaign_policy VALUES (?,?,?,?)",
            (opt.campaign, limit, 110000, json.dumps(opt.allocations)),
        )
        for task, n in [(Task.SELECT, 2), (Task.SAFETY, 8)]:
            for _ in range(n):
                db.execute(
                    "INSERT INTO calls(id,campaign,resolution,task,reserved_input,reserved_output,tokens) VALUES (?,?,?,?,?,?,?)",
                    (str(uuid4()), opt.campaign, str(link.source_failure), task, 700, 100, 800),
                )
    return ledger


@pytest.mark.parametrize("limit", [31, 32])
def test_replacement_catalog_charges_only_a_spare_request(tmp_path, monkeypatch, limit):
    ledger = prepare_source_ledger(tmp_path, monkeypatch, limit)
    opt = ledger.options
    with pytest.raises(Blocked, match="authentication_history_required"):
        ledger.reserve_catalog("replacement")
    with ledger.transaction() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS provider_checks(
            id TEXT PRIMARY KEY, campaign TEXT, credential_tag TEXT, created REAL,
            status INTEGER, result TEXT, UNIQUE(campaign,credential_tag))""")
        db.execute(
            "INSERT INTO provider_checks VALUES('original',?,'old',0,200,'authenticated')",
            (opt.campaign,),
        )
    with pytest.raises(Blocked, match="evidence_authorization"):
        ledger.reserve_catalog("replacement")
    ledger.authorize_evidence(4000)
    if limit == 31:
        with pytest.raises(Blocked, match="campaign_allocation"):
            ledger.reserve_catalog("replacement")
    else:
        ledger.reserve_catalog("replacement")
        with pytest.raises(Blocked, match="already_checked"):
            ledger.reserve_catalog("replacement")
    with ledger.snapshot() as db:
        assert ledger.allowance(db)["requests_left"] == 20
        assert ledger.allowance(db)["reservation_left"] == 106000
        assert db.execute("SELECT resolution FROM repair_evidence").fetchone()[0] is None
        assert db.execute("SELECT tokens FROM campaign_policy").fetchone()[0] == 110000
        assert ledger._campaign(db, engineering=True, starting=True) == opt.remote_plan(SOURCE_PLAN)
    with ledger.transaction() as db:
        ledger._campaign(db, engineering=True, task=Task.SELECT, needed=7500, resolution=uuid4())
    with pytest.raises(Blocked, match="evidence_consumed"):
        ledger.reserve_catalog("later")


def test_next_stage_keeps_floor_and_reserves_checks_atomically(tmp_path, monkeypatch):
    from time import time

    from resolveos.agent.routing import PRIMARY, ROUTINE, Resolution

    ledger = prepare_source_ledger(tmp_path, monkeypatch)
    monkeypatch.setattr(Ledger, "require_screening", lambda self: None)
    ledger.options = ledger.options.model_copy(update={"calls": 12})
    ledger.authorize_evidence(4000)
    with ledger.transaction() as db:
        db.execute(
            "INSERT INTO prior VALUES(?,?,?,?,?)", ("busy", PRIMARY, time() + 14400, 32, 180000)
        )
    assert ledger.preflight(readonly=True) == {"requests": 2, "reserved_tokens": 10000}
    run = Resolution(id=uuid4(), engineering=True)
    corr = uuid4()
    with pytest.raises(Blocked, match="daily_exhausted") as error:
        ledger.reserve(run, corr, PRIMARY, Task.REASON, "analysis", 2000, 600)
    assert 14390 < error.value.delay < 14405
    with ledger.transaction() as db:
        assert not db.execute("SELECT resolution FROM repair_evidence").fetchone()[0]
        db.execute("INSERT INTO state(model,cooldown) VALUES(?,?)", (SAFETY, time() + 90))

    def propose():
        return ledger.reserve(
            run, corr, ROUTINE, Task.SELECT, "select", 2200, 600, dependencies=(Task.SAFETY,)
        )

    with pytest.raises(Blocked, match="circuit_open"):
        propose()
    with ledger.transaction() as db:
        assert not db.execute("SELECT resolution FROM repair_evidence").fetchone()[0]
        db.execute("UPDATE state SET cooldown=0")
    ticket = propose()
    ledger.finish(ticket, "ok", 200, 55, {}, 1200, 300)
    with pytest.raises(Blocked, match="minute_exhausted"):
        ledger.reserve(run, uuid4(), SAFETY, Task.SAFETY, "assess", 200, 100)
    check = ledger.reserve(run, corr, SAFETY, Task.SAFETY, "assess", 200, 100)
    ledger.finish(check, "unknown", 0, 0, {})
    ledger.release_stage(corr)
    with ledger.snapshot() as db:
        assert not db.execute("SELECT 1 FROM stage_holds").fetchone()
        assert ledger.allowance(db)["reservation_left"] == 106000 - 2800 - 300
        assert (
            db.execute(
                "SELECT sum(tokens) FROM calls WHERE correlation=?", (str(corr),)
            ).fetchone()[0]
            == 1800
        )


def test_reproduction_grant_does_not_reopen_existing_grant(tmp_path, monkeypatch):
    from resolveos.agent.routing import ROUTINE, Resolution

    ledger = prepare_source_ledger(tmp_path, monkeypatch)
    monkeypatch.setattr(Ledger, "require_screening", lambda self: None)
    ledger.authorize_evidence(4000)
    old = Resolution(id=uuid4(), engineering=True)
    ticket = ledger.reserve(old, uuid4(), ROUTINE, Task.SELECT, "select", 2200, 600)
    ledger.finish(ticket, "validated", 200, 25, {}, 1700, 200)
    opts = ledger.options
    ledger.options = opts.model_copy(
        update={"repair_link": opts.repair_link.model_copy(update={"allocation_run": old.id})}
    )
    for amount in (0, 2799, 2801, 40001):
        with pytest.raises(Blocked):
            ledger.authorize_reproduction(amount)
    ledger.authorize_reproduction(2800)
    with pytest.raises(Blocked):
        ledger.authorize_reproduction(2800)
    with ledger.snapshot() as db:
        assert ledger.allowance(db)["reservation_left"] == 106000
        assert db.execute("SELECT resolution FROM repair_evidence").fetchone()[0] == str(old.id)
    fresh = uuid4()
    with ledger.transaction() as db:
        ledger._campaign(db, engineering=True, task=Task.SELECT, needed=4000, resolution=fresh)
        with pytest.raises(Blocked, match="evidence_consumed"):
            ledger._campaign(
                db, engineering=True, task=Task.SELECT, needed=1000, resolution=uuid4()
            )
        assert db.execute("SELECT resolution FROM reproduction_grants").fetchone()[0] == str(fresh)


def test_diagnostics_use_bound_evidence_allowance(tmp_path, monkeypatch):
    ledger = prepare_source_ledger(tmp_path, monkeypatch)
    ledger.authorize_evidence(4000)
    monkeypatch.setattr(Ledger, "require_screening", lambda self: None)
    cfg = Config(_env_file=None, options=ledger.options)
    before = ledger.options.ledger.read_bytes()
    state = diagnostics(cfg)
    assert state["reserved_units_left"] == 106000 and state["requests_left"] == 70
    assert state["campaign"] == "headroom"
    assert before == ledger.options.ledger.read_bytes()


def test_evidence_grant_requires_exact_shortfall_and_preserves_old_pool(tmp_path, monkeypatch):
    ledger = prepare_source_ledger(tmp_path, monkeypatch)
    opt = ledger.options
    link = opt.repair_link
    with pytest.raises(Blocked, match="campaign_allocation"):
        ledger.authorize_evidence(3999)
    with pytest.raises(Blocked, match="evidence_authorization"):
        ledger.authorize_evidence(4001)
    ledger.authorize_evidence(4000)
    with pytest.raises(Blocked, match="evidence_authorization"):
        ledger.authorize_evidence(4000)
    with ledger.snapshot() as db:
        assert ledger.allowance(db)["reservation_left"] == 106000
        assert ledger.allowance(db)["requests_left"] == 70
        assert ledger._campaign(db, engineering=True, starting=True) == opt.remote_plan(SOURCE_PLAN)
    rid = uuid4()
    with ledger.transaction() as db:
        ledger._campaign(db, engineering=True, task=Task.SELECT, needed=7500, resolution=rid)
        assert db.execute("SELECT resolution FROM repair_evidence").fetchone()[0] == str(rid)
        assert db.execute("SELECT tokens FROM campaign_policy").fetchone()[0] == 110000
        assert db.execute("SELECT resolution FROM repair_pool").fetchone()[0] == str(
            link.source_failure
        )
        with pytest.raises(Blocked, match="evidence_consumed"):
            ledger._campaign(db, engineering=True, task=Task.SELECT, needed=1, resolution=uuid4())
        with pytest.raises(Blocked, match="evidence_consumed"):
            ledger._campaign(db, engineering=True, starting=True)
        ledger.options = opt.model_copy(
            update={"repair_link": link.model_copy(update={"issue": uuid4()})}
        )
        with pytest.raises(Blocked, match="evidence_authorization"):
            ledger.allowance(db)


def test_source_link_rejects_skipped_or_reused_predecessor(tmp_path):
    raw = scoped_options(tmp_path).model_dump()
    for changes in (
        {"source_checkpoint": None},
        {"source_run": raw["repair_link"]["source_failure"]},
    ):
        with pytest.raises(ValidationError):
            Options.model_validate(raw | {"repair_link": raw["repair_link"] | changes})


def test_source_ids_survive_deduplication_and_reproduction():
    source = dict(
        symbol="example.py:read",
        first=4,
        start=4,
        end=5,
        source="def read():\n    return 1",
        sha="sha",
        revision="revision",
    )
    rows = [
        Action(id=uuid4(), run_id=uuid4(), status="SUCCEEDED", observation={"data": source})
        for _ in range(2)
    ]
    recent = source_context(rows)
    assert recent[0]["observation"]["data"] == source
    assert recent[1]["observation"]["data"] == {"same_as": str(rows[0].id)}
    tools = ["reproduce", "hypothesis", "candidate", "inspect_symbol", "conflicts"]

    def view(n):
        return engineering_input(
            dict(
                tools=[dict(name=t, parameters=t) for t in tools],
                schemas=dict.fromkeys(tools, {}),
                untrusted=dict(
                    engineering={"source_resume": True, "intake": {"label": "BUG"}},
                    recent=recent,
                    budget={"used": {"attempts": 0, "executions": n}},
                ),
            )
        )

    initial = view(0)
    assert set(observations(initial)) == {str(row.id) for row in rows}
    assert set(initial["schemas"]) == {"reproduce"}
    assert engineering_route(initial)[0] == Task.SELECT
    recent.append(
        dict(
            status="SUCCEEDED",
            decision={"action": {"tool": "reproduce"}},
            observation={"data": {"receipt": "test"}},
        )
    )
    after = view(1)
    assert "hypothesis" in after["schemas"] and "reproduce" not in after["schemas"]
    assert engineering_route(after)[0] == Task.REASON


def test_source_projection_keeps_pages_citations_and_contrary_evidence():
    source = dict(
        symbol="file.py:read",
        first=1,
        start=1,
        end=75,
        source="def read():\n    return 1",
        sha="sha",
        revision="revision",
        possible_callers=["other.py:use"],
        uncertainty="static only",
    )
    later = source | {"first": 41, "source": "    return 2"}
    previous, duplicate, page = [
        Action(id=uuid4(), run_id=uuid4(), status="SUCCEEDED", observation={"data": src})
        for src in (source, source, later)
    ]
    recent = source_context([previous, duplicate, page])
    fresh = str(uuid4())
    current = recent[0] | {"id": fresh}
    current.pop("run")
    recent.append(current)
    recent.append(
        current | {"id": str(uuid4()), "observation": {"data": source, "truncated": True}}
    )
    data = dict(
        untrusted=dict(
            engineering={"baseline": "revision", "source_resume": True},
            objective="Explain the discrepancy",
            human=[{"response": "Use the original scope"}],
            recent=recent,
        ),
        memory=[
            dict(id="fact", body="Counts match", trusted=False, mandatory=True),
            dict(
                id="counter", body="Counts differ", trusted=False, mandatory=True, truncated=False
            ),
        ],
        tools=[dict(name="reproduce", parameters="Profile")],
        schemas={"Profile": {"required": ["name"]}},
    )
    before = json.dumps(data)
    index = json.loads(source_text(data, selection=True))["untrusted"]["inspections"]
    assert set(index) == set(observations(data))
    assert all("source" not in item for item in index.values())
    assert index[str(page.id)]["first"] == 41
    wire = json.loads(source_text(data))
    assert before == json.dumps(data)
    projected = wire["untrusted"]
    assert projected["human"] == data["untrusted"]["human"]
    assert projected["objective"] == data["untrusted"]["objective"]
    assert projected["engineering"] == data["untrusted"]["engineering"]
    inspected = projected["inspections"]
    assert set(inspected) == set(observations(data))
    assert projected["recent"] == [recent[-1]]
    assert inspected[str(previous.id)] == {k: v for k, v in source.items() if k != "revision"} | {
        "run": str(previous.run_id)
    }
    assert inspected[str(page.id)]["source"] == later["source"]
    assert inspected[str(page.id)]["first"] == 41
    assert inspected[str(duplicate.id)] == {
        "same_as": str(previous.id),
        "run": str(duplicate.run_id),
    }
    assert inspected[fresh]["same_as"] == str(previous.id)
    memory = wire["memory"]
    for row, original in zip(memory["rows"], data["memory"], strict=True):
        assert dict(zip(memory["columns"], row, strict=True)).items() >= original.items()
    assert wire["tools"] == {"reproduce": "Profile"} and wire["schemas"] == data["schemas"]


def test_source_binding_rejects_changed_page_version_or_screening():
    files = dict.fromkeys(EXPORT, "")
    path = "collection_crm/config.py"
    files[path] = "def example():\n    return True\n"
    target = Inspect(symbol=path + ":example")
    decision = Decision(
        summary="Inspect definition",
        evidence=[],
        action=Call(
            kind="CALL_TOOL",
            tool="inspect_symbol",
            arguments=target.model_dump_json(),
            expected="Source page",
        ),
    )
    checks = dict(guard="passed", digest=digest(decision.model_dump_json()), safety_by=SAFETY)
    row = Action(
        id=uuid4(),
        run_id=uuid4(),
        status="SUCCEEDED",
        decision=decision.model_dump(mode="json"),
        observation={"data": inspect(files, target)},
        source_version=1,
        finished=datetime.now(UTC),
        usage={"checks": checks},
    )
    with pytest.raises(Failure, match="safety_required"):
        validate_source(row, files, 1)
    checks["safety_allow"] = False
    with pytest.raises(Failure, match="safety_required"):
        validate_source(row, files, 1)
    checks["safety_allow"] = True
    assert validate_source(row, files, 1)[:2] == (str(row.run_id), str(row.id))
    with pytest.raises(Failure, match="stale_handoff"):
        validate_source(row, files, 2)
    with pytest.raises(Failure, match="changed_evidence"):
        validate_source(row, files | {path: files[path] + "\n"}, 1)
    checks["guard"] = "quarantined"
    with pytest.raises(Failure, match="assessment_required"):
        validate_source(row, files, 1)
    checks["guard"] = "passed"
    row.observation["data"]["first"] += 1
    with pytest.raises(Failure, match="changed_evidence"):
        validate_source(row, files, 1)
