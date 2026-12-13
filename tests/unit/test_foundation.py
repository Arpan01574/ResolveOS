import secrets
import time
from uuid import uuid4

import httpx
import jwt
import pytest
from pydantic import ValidationError

from resolveos.auth.passwords import hash_password, verify
from resolveos.auth.permissions import Access, Permission
from resolveos.auth.tokens import issue_token, subject
from resolveos.core.config import Settings
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.domain.schemas import Login, OrganizationInput, Page, Reply, Report
from resolveos.main import create_app
from tests.disposable import endpoint


@pytest.mark.parametrize(
    "changes",
    [
        {"jwt_secret": "short"},
        {"jwt_secret": "a" * 48},
        {"jwt_secret": "replace-me-" + secrets.token_hex(24)},
        {"database_url": "sqlite:///project"},
        {"environment": "production", "debug": True},
        {"jwt_minutes": 0},
        {"pool_size": -1},
    ],
)
def test_settings(config, changes):
    with pytest.raises(ValidationError):
        Settings(**(config.model_dump() | changes))


def test_target_cannot_be_redirected(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://production/db")
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://elsewhere/db")
    monkeypatch.setenv("TEST_DB_PASSWORD", "synthetic")
    url = endpoint()
    assert (url.host, url.port, url.username) == ("127.0.0.1", 55432, "resolveos_test")


def test_argon(password, digest):
    assert digest.startswith("$argon2id$")
    assert hash_password(password) != digest
    assert verify(password, digest)
    assert not verify(password + "x", digest)
    assert not verify(password, "garbage")
    with pytest.raises(ValueError):
        hash_password("tiny")


def test_roundtrip(config):
    uid = uuid4()
    assert subject(config, issue_token(config, uid).access_token) == uid


@pytest.mark.parametrize(
    "change",
    ["expired", "signature", "algorithm", "iss", "aud", "sub", "missing", "future", "malformed"],
)
def test_token_rejection(config, change):
    key = config.jwt_secret.get_secret_value()
    token = issue_token(config, uuid4()).access_token
    claims = jwt.decode(token, key, algorithms=["HS256"], audience=config.jwt_audience)
    if change == "expired":
        claims.update(iat=1, exp=2)
    elif change == "missing":
        del claims["exp"]
    elif change == "future":
        claims["iat"] = int(time.time()) + 60
    else:
        claims[change] = "bad"
    signed = jwt.encode(
        claims,
        secrets.token_hex(32) if change == "signature" else key,
        algorithm="HS384" if change == "algorithm" else "HS256",
    )
    with pytest.raises(Failure):
        subject(config, "x.y.z" if change == "malformed" else signed)


@pytest.mark.parametrize(
    "role,all_issues,audit,manage",
    [
        (Role.REQUESTER, False, False, False),
        (Role.STAKEHOLDER, True, False, False),
        (Role.ENGINEER, True, True, False),
        (Role.ADMIN, True, True, True),
    ],
)
def test_permissions(role, all_issues, audit, manage):
    access = Access(uuid4(), uuid4(), role)
    for p in (Permission.ISSUE_CREATE, Permission.ISSUE_MESSAGE_WRITE, Permission.ISSUE_READ_OWN):
        access.require(p)
    assert access.allows(Permission.ISSUE_READ_ALL) == all_issues
    assert access.allows(Permission.ISSUE_AUDIT_READ) == audit
    assert access.allows(Permission.ORGANIZATION_USER_MANAGE) == manage
    if not audit:
        with pytest.raises(Failure):
            access.require(Permission.ISSUE_AUDIT_READ)


@pytest.mark.parametrize(
    "schema,payload",
    [
        (Login, {"email": "no", "password": "x" * 20}),
        (Login, {"email": "u@example.org", "password": "x" * 257}),
        (Login, {"email": "u@example.org", "password": "short"}),
        (Report, {"problem_statement": "  "}),
        (Report, {"title": "x" * 201, "problem_statement": "x"}),
        (Report, {"problem_statement": "\0"}),
        (Reply, {"content": "a" * 10001}),
        (Reply, {"content": "\n"}),
        (Page, {"limit": 101}),
        (OrganizationInput, {"name": "test", "slug": "not valid"}),
        (OrganizationInput, {"name": " ", "slug": "slug"}),
    ],
)
def test_invalid(schema, payload):
    with pytest.raises(ValidationError):
        schema.model_validate(payload)


async def test_offline(config):
    app = create_app(config)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        assert (await client.get("/health/live")).status_code == 200
        response = await client.get("/health/ready")
        assert response.status_code == 503
        assert "127.0.0.1" not in response.text
        paths = (await client.get("/openapi.json")).json()["paths"]
        issues = "/api/v1/organizations/{organization_id}/issues"
        issue = issues + "/{issue_id}"
        runs = issue + "/agent/runs"
        run = runs + "/{run_id}"
        original = {
            "/health/live",
            "/health/ready",
            "/api/v1/auth/login",
            "/api/v1/auth/me",
            issues,
            issue,
            issue + "/messages",
            issue + "/events",
        }
        agent = {
            runs,
            run,
            run + "/events",
            run + "/resume",
            run + "/cancel",
            run + "/interrupts/{interrupt_id}/respond",
            runs + "/engineering",
            runs + "/dispatch",
            run + "/interrupts/{interrupt_id}/share",
            run + "/engineering",
            run + "/engineering/attempts/{attempt_id}",
        }
        product = {
            issue + "/product" + part
            for part in ("", "/runs", "/authority", "/disclose", "/resolve", "/tickets", "/archive")
        }
        inbox = issues.removesuffix("/issues") + "/notifications"
        flow = {
            issues.removesuffix("/issues") + "/workspace",
            issues.removesuffix("/issues") + "/workspace/issues",
            issue + "/knowledge",
            issues.removesuffix("/issues") + "/operations",
            issue + "/flow",
            inbox,
            inbox + "/{notice_id}/read",
        }
        assert set(paths) == original | agent | product | flow
        for path in agent | product | flow:
            assert all(
                operation.get("security") == [{"HTTPBearer": []}]
                for operation in paths[path].values()
            )
