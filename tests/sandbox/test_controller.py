import json
import os
import sys
from uuid import uuid4

import pytest

from resolveos.sandbox import controller, docker, profiles
from resolveos.sandbox.workspace import Workspace


@pytest.fixture
def ws(monkeypatch, tmp_path):
    monkeypatch.setenv("RESOLVEOS_ARTIFACTS", str(tmp_path))
    return Workspace.create()


def test_unavailable(ws, monkeypatch):
    monkeypatch.setattr(docker.shutil, "which", lambda _: None)
    result = controller.run(ws.id, "crm_regression")
    assert result.status == "INFRASTRUCTURE_ERROR"
    assert result.error == "docker_cli_missing" and result.tests_passed == 0
    assert controller.record(ws.id, result.execution_id) == result
    assert controller.run(ws.id, "anything").status == "REJECTED"
    with pytest.raises(ValueError):
        controller.record(ws.id, uuid4())


def test_timeout_requires_running_probe(ws, monkeypatch):
    def expire(self):
        raise TimeoutError

    monkeypatch.setattr(docker.Docker, "start", expire)
    assert controller.run(ws.id, "timeout_probe").status == "INFRASTRUCTURE_ERROR"


def test_prune_and_recover(ws, monkeypatch):
    monkeypatch.setattr(docker.shutil, "which", lambda _: None)
    result = controller.run(ws.id, "isolation")
    result.status = "RUNNING"
    result.cleanup = "pending"
    directory = ws.folder / str(result.execution_id)
    result.persist(directory)
    monkeypatch.setattr(docker.Docker, "cleanup", lambda self: True)
    assert controller.recover(ws.id) == 1
    assert controller.record(ws.id, result.execution_id).error == "abandoned_execution"
    controller.recover(ws.id, prune=True)
    assert not directory.exists()
    assert Workspace.load(ws.id) == ws


@pytest.mark.parametrize(
    "outcome,status",
    [
        ("timeout", "TIMED_OUT"),
        ("startup", "INFRASTRUCTURE_ERROR"),
        ("failed", "FAILED"),
        ("missing", "INFRASTRUCTURE_ERROR"),
        ("cleanup", "INFRASTRUCTURE_ERROR"),
    ],
)
def test_recovery(ws, monkeypatch, outcome, status):
    cleaned = []

    def begin(self):
        self.started = True

    def cleanup(self):
        cleaned.append(self.label)
        return outcome != "cleanup"

    def execute(driver, source, suite):
        assert (source / "collection_crm" / "analytics.py").is_file()
        assert not (source / "evaluation_fixtures").exists()
        if outcome == "timeout":
            raise TimeoutError
        if outcome == "startup":
            raise docker.Infrastructure("container_start")
        if outcome == "missing":
            return docker.Output(0, "", "")
        checks = dict.fromkeys(profiles.SUITES[suite], True)
        checks["catalog"] = outcome != "failed"
        return docker.Output(int(outcome == "failed"), json.dumps(checks), "")

    monkeypatch.setattr(docker.Docker, "start", begin)
    monkeypatch.setattr(docker.Docker, "cleanup", cleanup)
    monkeypatch.setattr(controller, "execute", execute)
    result = controller.run(ws.id, "crm_regression")
    assert result.status == status
    assert cleaned == [f"{docker.LABEL}={result.execution_id}"]
    if outcome != "cleanup":
        assert not (ws.folder / str(result.execution_id) / "source").exists()
    if outcome == "failed":
        assert result.tests_failed == 1 and result.container_exit_code == 1


def test_bounds_and_kill():
    result = docker.capture(
        [
            sys.executable,
            "-c",
            "import sys;sys.stdout.write('a'*400000);sys.stderr.write('b'*400000)",
        ],
        10,
        dict(os.environ),
    )
    assert result.stdout_truncated and result.stderr_truncated
    assert len(result.stdout) == len(result.stderr) == docker.CAP
    with pytest.raises(TimeoutError):
        docker.capture([sys.executable, "-c", "import time;time.sleep(5)"], 0.1, dict(os.environ))


@pytest.mark.parametrize("output", ["passed", "{}", '{"isolation":1}', '{"isolation":false}'])
def test_forged(output):
    with pytest.raises(docker.Infrastructure):
        profiles.parse(docker.Output(0, output, ""), "isolation")


def test_restriction_arguments(ws, monkeypatch):
    commands = []

    def command(*args, **kwargs):
        commands.append((args, kwargs))
        return docker.Output(0, "", "")

    driver = docker.Docker(uuid4(), 90)
    monkeypatch.setattr(driver, "command", command)
    profiles.execute(driver, ws.folder, "isolation")
    assert "none" in commands[-1][0]
    profiles.execute(driver, ws.folder, "crm_regression")
    assert "--internal" in commands[1][0]
    args, kwargs = next((a, b) for a, b in commands if "candidate" in a)
    assert set(kwargs["env"]) == {"CRM_HOST", "CRM_PORT", "CRM_API_PASSWORD", "CRM_API_KEY"}
    assert {
        "--pull=never",
        "--read-only",
        "--cap-drop=ALL",
        "no-new-privileges",
        "--cpus=1",
        "--memory=512m",
        "--pids-limit=128",
        "10001:10001",
    } <= set(args)
    assert all("docker.sock" not in item and "--privileged" not in item for item in args)
    assert any(item.endswith(",readonly") for item in args)
    assert "--mount" not in commands[-1][0]


def test_scoped_cleanup(monkeypatch):
    driver = docker.Docker(uuid4(), 90)
    ids = iter(["a" * 64, "", "b" * 64, ""])
    commands = []

    def command(*args):
        commands.append(args)
        if "--filter" in args:
            assert "label=" + driver.label in args
            return docker.Output(0, next(ids), "")
        return docker.Output(0, "", "")

    monkeypatch.setattr(driver, "command", command)
    assert driver.cleanup()
    assert ("rm", "-fv", "a" * 64) in commands
    assert ("network", "rm", "b" * 64) in commands
