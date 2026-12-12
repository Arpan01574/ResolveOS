"""Trusted deployment operator entry points."""

import argparse
import asyncio
import getpass
import warnings
from uuid import UUID

import uvicorn
from asyncpg import PostgresError  # type: ignore[import-untyped]  # Driver startup failures
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from resolveos.core.config import DatabaseSettings, Settings
from resolveos.core.errors import Failure
from resolveos.domain.enums import Role
from resolveos.domain.schemas import Assignment, NewUser, OrganizationInput
from resolveos.services.organizations import bootstrap, provision


def prompt(email: str, name: str) -> NewUser:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("Password (12-256 characters): ")
        if password != getpass.getpass("Confirm password: "):
            raise Failure(400, "passwords_differ")
    return NewUser.model_validate(dict(email=email, password=password, full_name=name))


async def operate(args: argparse.Namespace, new_user: NewUser | None) -> UUID:
    engine = create_async_engine(
        DatabaseSettings().database_url.get_secret_value(), hide_parameters=True
    )
    try:
        async with async_sessionmaker(engine).begin() as db:
            if args.command == "bootstrap" and new_user:
                return await bootstrap(
                    db, OrganizationInput(name=args.name, slug=args.slug), new_user
                )
            assignment = Assignment(
                email=args.email, organization_id=args.organization_id, role=args.role
            )
            await provision(db, assignment, new_user)
            return assignment.organization_id
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="resolveos")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve")
    for action in ("bootstrap", "create-user", "add-member"):
        sub = commands.add_parser(action)
        sub.add_argument("--email", required=True)
        if action != "add-member":
            sub.add_argument("--full-name", required=True)
        if action == "bootstrap":
            sub.add_argument("--name", required=True)
            sub.add_argument("--slug", required=True)
        else:
            sub.add_argument("--organization-id", type=UUID, required=True)
            sub.add_argument("--role", choices=list(Role), type=Role, required=True)
    args = parser.parse_args()
    try:
        if args.command == "serve":
            from resolveos.main import create_app

            settings = Settings()
            uvicorn.run(
                create_app(settings),
                host=settings.host,
                port=settings.port,
                access_log=False,
                proxy_headers=False,
                log_level=settings.log_level.lower(),
            )
            return
        user = None if args.command == "add-member" else prompt(args.email, args.full_name)
        print("Organization", asyncio.run(operate(args, user)))
    except Failure as exc:
        parser.error(exc.code)
    except IntegrityError:
        parser.error("Duplicate organization, user or membership, or invalid reference")
    except ValidationError as exc:
        parser.error(
            "Invalid fields: " + ", ".join(str(e["loc"]) for e in exc.errors(include_input=False))
        )
    except (getpass.GetPassWarning, EOFError):
        parser.error("A secure interactive terminal is required")
    except (SQLAlchemyError, PostgresError, OSError):
        parser.error("Database operation failed")
