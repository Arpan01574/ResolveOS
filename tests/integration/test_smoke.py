"""Exercise the installed server over TCP, including a full process restart."""

import os
import socket
import subprocess
import sys
import time
from argparse import Namespace
from contextlib import contextmanager
from uuid import UUID, uuid4

import httpx
import pytest

from resolveos.cli import operate
from resolveos.domain.enums import Role
from resolveos.domain.schemas import NewUser

pytestmark = pytest.mark.integration


@contextmanager
def running():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-c", "from resolveos.cli import main; main()", "serve"],
        env={**os.environ, "HOST": "127.0.0.1", "PORT": str(port), "LOG_LEVEL": "ERROR"},
    )
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            deadline = time.monotonic() + 20
            while True:
                assert process.poll() is None, "Server exited"
                try:
                    assert client.get("/health/live").status_code == 200
                    break
                except httpx.ConnectError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(0.1)
            assert client.get("/health/ready").status_code == 200
            yield client
    finally:
        process.terminate()
        process.wait(timeout=10)


async def test_tcp_restart(database, config, password, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", database)
    monkeypatch.setenv("JWT_SECRET", config.jwt_secret.get_secret_value())
    monkeypatch.setenv("ENVIRONMENT", "testing")
    tag = uuid4().hex

    def user(name):
        return NewUser(email=f"{name}{tag}@example.org", password=password, full_name=name)

    def login(client, name):
        response = client.post(
            "/api/v1/auth/login", json={"email": user(name).email, "password": password}
        )
        assert response.status_code == 200
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    with running() as client:
        org = await operate(Namespace(command="bootstrap", name="Test", slug=tag), user("admin"))
        await operate(Namespace(command="bootstrap", name="Other", slug=tag + "b"), user("outside"))
        for name in ("reporter", "peer"):
            await operate(
                Namespace(
                    command="create-user",
                    organization_id=org,
                    email=user(name).email,
                    role=Role.REQUESTER,
                ),
                user(name),
            )
        headers = login(client, "reporter")
        admin = login(client, "admin")
        report = "The collection dashboard is showing incorrect numbers."
        path = f"/api/v1/organizations/{org}/issues"
        created = client.post(path, headers=headers, json={"problem_statement": report})
        assert created.status_code == 201
        issue = path + "/" + str(UUID(created.json()["id"]))
        row = client.get(issue, headers=headers).json()
        assert (row["classification"], row["status"], row["version"]) == ("UNKNOWN", "NEW", 1)
        assert client.get(issue + "/messages", headers=headers).json()[0]["content"] == report
        assert (
            client.get(issue + "/events", headers=admin).json()[0]["event_type"] == "ISSUE_CREATED"
        )
        assert (
            client.post(
                issue + "/messages", headers=headers, json={"content": "Yesterday's totals"}
            ).status_code
            == 201
        )
        for name in ("peer", "outside"):
            assert client.get(issue, headers=login(client, name)).status_code == 404
    with running() as restarted:
        assert restarted.get(issue, headers=headers).json()["version"] == 2
        events = restarted.get(issue + "/events", headers=admin).json()
        assert [r["event_type"] for r in events] == ["ISSUE_CREATED", "MESSAGE_ADDED"]
