import secrets
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from resolveos.auth.passwords import hash_password
from resolveos.auth.tokens import issue_token
from resolveos.core.config import Settings
from resolveos.domain.enums import Role
from resolveos.main import create_app
from resolveos.persistence.models import Membership, Organization, User
from tests.disposable import disposable, migrate


@pytest.fixture(scope="session")
def database():
    with disposable() as url:
        migrate(url, "upgrade", "head")
        yield url


@pytest.fixture(scope="session")
def password():
    return secrets.token_urlsafe(24)


@pytest.fixture(scope="session")
def digest(password):
    return hash_password(password)


@pytest.fixture
def config():
    return Settings(
        _env_file=None,
        environment="testing",
        jwt_secret=secrets.token_hex(32),
        database_url="postgresql+asyncpg://invalid@127.0.0.1:1/absent",
        debug=False,
    )


@pytest.fixture
async def ctx(database, config, digest, password):
    settings = Settings(database_url=database, jwt_secret=config.jwt_secret, environment="testing")
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        factory = app.state.sessions
        slug = uuid4().hex
        first = Organization(slug=slug, name="North")
        other = Organization(slug=slug + "b", name="South")
        roles = {
            "owner": Role.REQUESTER,
            "peer": Role.REQUESTER,
            "admin": Role.ADMIN,
            "engineer": Role.ENGINEER,
            "stake": Role.STAKEHOLDER,
            "outside": Role.ADMIN,
        }
        users = {
            name: User(email=f"{name}{slug}@example.org", full_name=name, password_hash=digest)
            for name in roles
        }
        async with factory.begin() as db:
            db.add_all([first, other, *users.values()])
            await db.flush()
            for name, role in roles.items():
                db.add(
                    Membership(
                        organization_id=(other if name == "outside" else first).id,
                        user_id=users[name].id,
                        role=role,
                    )
                )

        def auth(name="owner"):
            return {"Authorization": "Bearer " + issue_token(settings, users[name].id).access_token}

        path = f"/api/v1/organizations/{first.id}/issues"
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield SimpleNamespace(
                client=client,
                db=factory,
                users=users,
                org=first,
                other=other,
                auth=auth,
                path=path,
                password=password,
                config=settings,
            )


@pytest.fixture
async def issue(ctx):
    response = await ctx.client.post(
        ctx.path, headers=ctx.auth(), json={"problem_statement": "  Unclear totals\n"}
    )
    assert response.status_code == 201, response.text
    return ctx.path + "/" + response.json()["id"]
