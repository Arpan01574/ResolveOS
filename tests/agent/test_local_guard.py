"""Offline contracts. These tests cannot certify a model or create a benign verdict."""

from concurrent.futures import Future
from time import time
from uuid import uuid4

import pytest

from resolveos.agent import local_guard as guard
from resolveos.agent.guard_assets import verify
from resolveos.agent.orchestration import MultiModel
from resolveos.agent.quota import Blocked, Ledger, planning_units
from resolveos.agent.readiness import diagnostics
from resolveos.agent.routing import GUARD, PRIMARY, ROUTINE, SAFETY, SECONDARY, Resolution, Task
from resolveos.flow.contracts import Settings
from resolveos.ops.generation import generation
from tests.agent.test_closure import repair_options
from tests.agent.test_orchestration import config, request


def test_generic_labels_are_valid_only_for_the_verified_checkpoint(monkeypatch):
    labels = {0: "LABEL_0", 1: "LABEL_1"}
    assert guard.malicious_index(labels) == 1
    with pytest.raises(ValueError, match="guard_label_mapping"):
        guard.malicious_index({0: "LABEL_1", 1: "LABEL_0"})
    monkeypatch.setattr(guard, "REVISION", "unverified")
    with pytest.raises(ValueError, match="guard_label_mapping"):
        guard.malicious_index(labels)


def test_label_direction_binary_boundary_and_nonfinite_outputs():
    assert guard.malicious_index({0: "MALICIOUS", 1: "BENIGN"}) == 0
    assert guard.malicious_index({1: "malicious", 0: "benign"}) == 1
    assert guard.probability([1000.0, -1000.0], 0) == 1.0
    assert guard.probability([0.0, 0.0], 1) >= guard.THRESHOLD
    for labels in [{0: "SAFE", 1: "UNSAFE"}, {0: "BENIGN", 2: "MALICIOUS"}]:
        with pytest.raises(ValueError):
            guard.malicious_index(labels)
    for invalid in [[1.0], [0.0, float("inf")], [float("nan"), 0.0], [0.0, 1.0, 2.0], [False, 0.0]]:
        with pytest.raises(ValueError):
            guard.probability(invalid, 1)


def test_every_token_and_boundary_retained_with_special_tokens():
    for n in [1, 509, 510, 511, 892, 893, 8193]:
        source = list(range(n))
        parts = list(guard.windows(source, 2))
        assert all(len(part) + 2 <= 512 for part in parts)
        assert parts[0] + [i for w in parts[1:] for i in w[guard.OVERLAP :]] == source
        for a, b in zip(parts, parts[1:], strict=False):
            assert a[-guard.OVERLAP :] == b[: guard.OVERLAP]
        for k in (0, n // 2, max(0, n - 32), max(0, min(n - 1, 498))):
            assert any(set(source[k : k + 32]) <= set(w) for w in parts)
    with pytest.raises(ValueError):
        list(guard.windows([], 2))


def test_asset_integrity_size_and_digest(tmp_path):
    path = tmp_path / "config.json"
    with pytest.raises(ValueError):
        verify(path, "config.json")
    path.write_bytes(b"x" * 871)
    with pytest.raises(ValueError, match="integrity"):
        verify(path, "config.json")


def test_split_planning_retains_actual_debits_and_policy(tmp_path):
    opts = repair_options(
        tmp_path, protect_repair=True, allocations={Task.SAFETY: 16, Task.VERIFY: 2}, assessments=16
    )
    original = Ledger(opts)
    assert original.preflight() == {"requests": 75, "reserved_tokens": 144576}
    original.reserve_catalog("synthetic-test")
    with original.transaction() as db:
        db.execute(
            "INSERT INTO state(model,remaining_requests,reset_requests) VALUES(?,?,?)",
            (GUARD, 0, time() + 7200),
        )
        db.execute("INSERT INTO prior VALUES('legacy',?,?,?,?)", (GUARD, time() + 7200, 100, 51200))
        before = original.allowance(db)
        policy = tuple(db.execute("SELECT * FROM campaign_policy").fetchone())
    with pytest.raises(Blocked, match="provider_limit"):
        original.preflight(readonly=True)
    local = Ledger(opts.model_copy(update={"guard_backend": "local"}))
    with local.snapshot() as db:
        pending = local._campaign(db, engineering=True, starting=True)
        assert sum(pending.values()) == 27
        demand = {}
        for task, count in pending.items():
            model = opts.targets(task)[0]
            demand[model] = count + demand.get(model, 0)
        assert demand == {ROUTINE: 5, PRIMARY: 4, SECONDARY: 2, SAFETY: 16}
        assert sum(planning_units(m) * v for m, v in demand.items()) == 120000
        assert tuple(db.execute("SELECT * FROM campaign_policy").fetchone()) == policy
        assert before == local.allowance(db) and before["requests_left"] == 79
        assert db.execute("SELECT requests FROM prior").fetchone()[0] == 100
    with pytest.raises(Blocked, match="guard_backend_mismatch"):
        local.reserve(Resolution(id=uuid4()), uuid4(), GUARD, Task.SCREEN, "message", 496, 16)


def test_interrupted_local_window_budget_is_durable_and_separate(tmp_path):
    options = repair_options(tmp_path, guard_backend="local", scans=2)
    ledger = Ledger(options)
    r = Resolution(id=uuid4())
    ticket = ledger.start_local(r, uuid4(), "digest", 1, "message")
    ledger.finish_local(ticket, "error", 0, 0, 0.2, None)
    ledger.start_local(r, uuid4(), "digest", 1, "message")
    with pytest.raises(Blocked, match="screen_budget"):
        Ledger(options).start_local(r, uuid4(), "digest", 1, "message")
    with ledger.snapshot() as db:
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0
        assert ledger.allowance(db)["requests_left"] == 80
        assert not ledger.local_evidence(db, options.campaign, r.id)


async def test_unprepared_backend_refuses_preview_and_generation(tmp_path, monkeypatch):
    org = uuid4()
    cfg = config(tmp_path, org)
    cfg.options = repair_options(tmp_path)
    Ledger(cfg.options).preflight()
    hosted = generation(cfg, Settings())
    cfg.options = repair_options(tmp_path, guard_backend="local")
    assert generation(cfg, Settings()) != hosted
    monkeypatch.setattr(guard, "RECEIPT", tmp_path / "missing.json")
    with pytest.raises(Blocked, match="local_guard_unavailable"):
        Ledger(cfg.options).preflight(readonly=True)
    assert diagnostics(cfg)["engineering"] == "local_guard_unavailable"
    assert GUARD not in diagnostics(cfg)["remaining"]
    reply = await MultiModel(cfg, org).generate(request())
    assert reply.error == "local_guard_unavailable" and not reply.invocations
    assert reply.checks["sent"] is False and "guard" not in reply.checks
    assert reply.checks["local_refusal"] == reply.error
    assert reply.checks["independent_review_invoked"] is False
    with Ledger(cfg.options).snapshot() as db:
        assert db.execute("SELECT count(*) FROM calls").fetchone()[0] == 0


async def test_deadline_cancels_pending_work_and_cannot_grant_a_pass(monkeypatch, tmp_path):
    future = Future()
    monkeypatch.setattr(guard, "_submit", lambda *args: future)
    with pytest.raises(TimeoutError):
        await guard.run("ready", None, 0.01)
    assert future.cancelled()

    def expired(*args):
        raise TimeoutError

    monkeypatch.setattr(guard, "_submit", expired)
    org = uuid4()
    reply = await MultiModel(config(tmp_path, org, guard_backend="local"), org).generate(request())
    assert reply.error == "local_guard_timeout" and not reply.invocations
    assert reply.checks.get("guard") != "passed"
