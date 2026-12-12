from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from pydantic import ValidationError

from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.routing import (
    GUARD,
    PRIMARY,
    ROUTINE,
    SAFETY,
    SECONDARY,
    Options,
    Resolution,
    Task,
    select,
)


def test_roles_and_routes():
    o = Options()
    assert o.targets(Task.CLASSIFY) == (ROUTINE, PRIMARY)
    assert o.targets(Task.PLAN) == (PRIMARY, SECONDARY)
    assert o.targets(Task.VERIFY) == (SECONDARY,)
    assert o.targets(Task.SAFETY) == (SAFETY,)
    assert o.targets(Task.SCREEN) == (GUARD,)
    assert o.quota(PRIMARY)[-1] == 180000 and o.quota(GUARD)[-1] == 450000
    with pytest.raises(ValidationError):
        Options(routes={Task.SAFETY: PRIMARY})
    for objective, target in [
        ("show me the current status", Task.CLASSIFY),
        ("help", Task.CLARIFY),
        ("Why is this blocked?", Task.REASON),
    ]:
        assert select({"untrusted": {"objective": objective}})[0] == target


def test_atomic_persisted_usage(tmp_path):
    o = Options(ledger=tmp_path / "ledger", quotas={PRIMARY: (30, 100, 500, 100)})

    def reserve(_):
        try:
            return Ledger(o).reserve(
                Resolution(id=uuid4()), uuid4(), PRIMARY, Task.REASON, "test", 20, 10
            )
        except Blocked as e:
            assert e.code == "daily_exhausted"

    with ThreadPoolExecutor(10) as workers:
        accepted = list(filter(None, workers.map(reserve, range(14))))
    assert len(accepted) == 3
    ledger = Ledger(o)
    assert ledger.finish(accepted[0], "ok", 200, 5, {}, 5, 5, 2) == 20
    with pytest.raises(Blocked, match="duplicate_settlement"):
        ledger.finish(accepted[0], "ok", 200, 5, {}, 5, 5)
    assert not reserve(0)
    assert ledger.reserve(Resolution(id=uuid4()), uuid4(), SECONDARY, Task.VERIFY, "test", 80, 20)


def test_header_limits_and_windows(tmp_path, monkeypatch):
    ledger = Ledger(Options(ledger=tmp_path / "ledger", quotas={PRIMARY: (2, 4, 100, 500)}))
    clock = 100000
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: clock)
    args = (Resolution(id=uuid4()), uuid4(), PRIMARY, Task.REASON, "test", 60, 10)
    first = ledger.reserve(*args)
    ledger.finish(
        first,
        "ok",
        200,
        3,
        {"x-ratelimit-remaining-tokens": "8", "x-ratelimit-reset-tokens": "1m5s"},
        55,
        8,
    )
    clock += 62
    with pytest.raises(Blocked, match="provider_limit"):
        ledger.reserve(*args)
    clock += 4
    second = ledger.reserve(*args)
    ledger.finish(second, "rate_limit", 429, 5, {"retry-after": "35"})
    with pytest.raises(Blocked, match="circuit_open"):
        ledger.reserve(*args)
    clock += 36
    with pytest.raises(Blocked, match="minute_exhausted"):
        ledger.reserve(*args)
    clock += 86400
    assert ledger.reserve(*args).remaining == 380


def test_restart_in_fresh_interpreter(tmp_path):
    import subprocess
    import sys

    path = tmp_path / "disk"
    script = """
import sys
from uuid import uuid4
from resolveos.agent.quota import Ledger,Blocked
from resolveos.agent.routing import Options,Resolution,Task,PRIMARY
ledger=Ledger(Options(ledger=sys.argv[1],campaign="restart",campaign_calls=1))
try:
    ledger.reserve(Resolution(id=uuid4()),uuid4(),PRIMARY,Task.REASON,"test",100,50)
    print("reserved")
except Blocked as exc:
    print(exc.code)
"""

    def start():
        return subprocess.check_output([sys.executable, "-c", script, str(path)], text=True).strip()

    assert start() == "reserved"
    assert start() == "campaign_exhausted"


def test_circuit_reset_and_scan_budget(tmp_path, monkeypatch):
    ledger = Ledger(Options(ledger=tmp_path / "ledger", scans=1))
    clock = 110000
    monkeypatch.setattr("resolveos.agent.quota.time", lambda: clock)
    res = Resolution(id=uuid4())
    args = (res, uuid4(), PRIMARY, Task.REASON, "test", 60, 10)
    for _ in range(3):
        ledger.finish(ledger.reserve(*args), "provider_server", 503, 1, {})
    with pytest.raises(Blocked, match="circuit_open"):
        ledger.reserve(*args)
    clock += 61
    assert ledger.reserve(*args)
    scan = (res, uuid4(), GUARD, Task.SCREEN, "user", 496, 16)
    ledger.reserve(*scan)
    with pytest.raises(Blocked, match="screen_budget"):
        ledger.reserve(*scan)


def test_prior_and_campaign_token_reservations(tmp_path):
    ledger = Ledger(Options(ledger=tmp_path / "ledger", campaign="bounded", campaign_tokens=100))
    with ledger.transaction() as db:
        db.execute(
            "INSERT INTO prior VALUES ('existing',?,?,?,?)", (PRIMARY, 9999999999, 30, 179980)
        )
    args = (Resolution(id=uuid4()), uuid4(), PRIMARY, Task.REASON, "test", 60, 10)
    with pytest.raises(Blocked, match="daily_exhausted"):
        ledger.reserve(*args)
    ledger.reserve(*args[:2], SECONDARY, *args[3:])
    with pytest.raises(Blocked, match="campaign_exhausted"):
        ledger.reserve(*args[:2], SECONDARY, *args[3:])


def test_campaign_reservation_survives_lower_reported_usage(tmp_path):
    opts = Options(ledger=tmp_path / "ledger", campaign="bounded", campaign_tokens=100)
    ledger = Ledger(opts)
    ticket = ledger.reserve(Resolution(id=uuid4()), uuid4(), PRIMARY, Task.REASON, "first", 60, 10)
    ledger.finish(ticket, "ok", 200, 1, {}, 5, 5)
    with pytest.raises(Blocked, match="campaign_exhausted"):
        Ledger(opts).reserve(Resolution(id=uuid4()), uuid4(), SECONDARY, Task.VERIFY, "next", 30, 1)
