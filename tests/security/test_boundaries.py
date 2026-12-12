from uuid import uuid4

import jwt
import pytest
from sqlalchemy import update

from resolveos.auth.tokens import issue_token
from resolveos.domain.enums import Role
from resolveos.persistence.models import Membership, Organization, User

pytestmark = pytest.mark.integration


async def test_log_and_error_redaction(ctx, monkeypatch):
    import io
    import json
    import logging

    from sqlalchemy.exc import OperationalError

    from resolveos.services import issues

    stream = io.StringIO()
    logger = logging.getLogger("resolveos.requests")
    monkeypatch.setattr(logger, "handlers", [logging.StreamHandler(stream)])
    auth = ctx.auth()
    private = ctx.password
    for fault, expected in [
        (RuntimeError(private), 500),
        (OperationalError(private, {}, ValueError(private)), 503),
    ]:

        async def broken(*args, err=fault):
            raise err

        monkeypatch.setattr(issues, "create", broken)
        response = await ctx.client.post(
            ctx.path + "?private=" + private, headers=auth, json={"problem_statement": private}
        )
        assert response.status_code == expected
        assert private not in response.text
        record = json.loads(stream.getvalue().splitlines()[-1])
        assert record["route"] == "/api/v1/organizations/{organization_id}/issues"
        assert record["request_id"] == response.headers["x-request-id"]
        assert record["exception"] == type(fault).__name__
    assert private not in stream.getvalue()
    assert auth["Authorization"].split()[1] not in stream.getvalue()
    assert str(ctx.org.id) not in stream.getvalue()


async def test_authentication(ctx):
    owner = ctx.users["owner"]
    key = ctx.config.jwt_secret.get_secret_value()
    expired = jwt.encode(
        dict(
            sub=str(owner.id), iat=1, exp=2, iss=ctx.config.jwt_issuer, aud=ctx.config.jwt_audience
        ),
        key,
        algorithm="HS256",
    )
    for token in (
        "",
        "Bearer garbage",
        "Basic password",
        "Bearer " + expired,
        "Bearer " + issue_token(ctx.config, uuid4()).access_token,
        ctx.auth()["Authorization"] + "x",
    ):
        response = await ctx.client.get(ctx.path, headers={"Authorization": token})
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
    login = "/api/v1/auth/login"
    for email, password in [
        (owner.email, ctx.password + "x"),
        ("missing@example.org", ctx.password),
    ]:
        response = await ctx.client.post(login, json={"email": email, "password": password})
        assert response.status_code == 401 and response.json()["error"] == "invalid_credentials"
    for override in (
        {"role": "ADMIN"},
        {"password": {"value": ctx.password}},
        {"password": ctx.password * 10},
        {"email": "invalid"},
    ):
        response = await ctx.client.post(
            login, json={"email": owner.email, "password": ctx.password} | override
        )
        assert response.status_code == 422 and ctx.password not in response.text
        assert "password_hash" not in response.text


async def test_login_window(ctx, monkeypatch):
    clock = 5.0
    monkeypatch.setattr("resolveos.auth.service.monotonic", lambda: clock)
    path = "/api/v1/auth/login"
    body = dict(email=ctx.users["owner"].email, password=ctx.password)
    for i in range(12):
        response = await ctx.client.post(path, json=body | {"email": f"missing{i}@example.org"})
        assert response.status_code == 401
    blocked = await ctx.client.post(path, json=body, headers={"X-Forwarded-For": "192.0.2.1"})
    assert blocked.status_code == 429 and blocked.json()["error"] == "login_rate_limited"
    clock += 60
    assert (await ctx.client.post(path, json=body)).status_code == 200


@pytest.mark.parametrize("role", ["outside", "peer"])
async def test_inaccessible(ctx, issue, role):
    headers = ctx.auth(role)
    for path in (issue, issue + "/messages", issue + "/events"):
        response = await ctx.client.get(path, headers=headers)
        assert response.status_code == (403 if role == "peer" and path.endswith("events") else 404)
    response = await ctx.client.post(issue + "/messages", headers=headers, json={"content": "mine"})
    assert response.status_code == 404
    listing = await ctx.client.get(ctx.path, headers=headers)
    if role == "peer":
        assert listing.json() == []
    else:
        assert listing.status_code == 404
        assert (
            await ctx.client.post(ctx.path, headers=headers, json={"problem_statement": "x"})
        ).status_code == 404
        swapped = issue.replace(str(ctx.org.id), str(ctx.other.id))
        for suffix in ("", "/messages", "/events"):
            assert (await ctx.client.get(swapped + suffix, headers=headers)).status_code == 404
        assert (
            await ctx.client.post(swapped + "/messages", headers=headers, json={"content": "x"})
        ).status_code == 404


async def test_internal_only(ctx, issue):
    for name in ("owner", "stake"):
        assert (await ctx.client.get(issue + "/events", headers=ctx.auth(name))).status_code == 403
    assert (
        await ctx.client.delete(issue + "/events", headers=ctx.auth("admin"))
    ).status_code == 405


async def test_overposting(ctx, issue):
    for field, value in {
        "actor_user_id": str(uuid4()),
        "role": "ADMIN",
        "reported_by": str(uuid4()),
        "organization_id": str(ctx.other.id),
        "classification": "BUG",
        "status": "NEW",
        "version": 99,
    }.items():
        response = await ctx.client.post(
            ctx.path, headers=ctx.auth(), json={"problem_statement": "text", field: value}
        )
        assert response.status_code == 422
    for extra in (
        {"message_type": "AGENT"},
        {"actor_user_id": str(ctx.users["admin"].id)},
        {"content": "  "},
    ):
        response = await ctx.client.post(
            issue + "/messages", headers=ctx.auth(), json={"content": "x"} | extra
        )
        assert response.status_code == 422


@pytest.mark.parametrize("change", ["role", "user", "membership", "organization"])
async def test_immediate_enforcement(ctx, issue, change):
    headers = ctx.auth("admin")
    admin = ctx.users["admin"]
    assert (await ctx.client.get(issue + "/events", headers=headers)).status_code == 200
    async with ctx.db.begin() as db:
        if change == "user":
            await db.execute(update(User).where(User.id == admin.id).values(is_active=False))
        elif change == "organization":
            await db.execute(
                update(Organization).where(Organization.id == ctx.org.id).values(is_active=False)
            )
        else:
            values = {"role": Role.REQUESTER} if change == "role" else {"is_active": False}
            await db.execute(
                update(Membership)
                .where(Membership.user_id == admin.id, Membership.organization_id == ctx.org.id)
                .values(**values)
            )
    response = await ctx.client.get(issue, headers=headers)
    assert response.status_code == (401 if change == "user" else 404)
    if change == "user":
        login = await ctx.client.post(
            "/api/v1/auth/login", json={"email": admin.email, "password": ctx.password}
        )
        assert login.status_code == 401
    elif change == "role":
        assert (await ctx.client.get(issue + "/events", headers=headers)).status_code == 403
    else:
        assert (await ctx.client.get("/api/v1/auth/me", headers=headers)).json()[
            "memberships"
        ] == []
