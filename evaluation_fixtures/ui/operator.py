"""Dedicated throwaway database, scripted history, offline API and worker."""

import argparse
import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from uuid import UUID

import uvicorn
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, update

from evaluation_fixtures.agent.fixture import ask, call, finish, runtime
from evaluation_fixtures.flow.fixture import (
    close,
    command,
    enroll,
    expedite,
    report,
    verify,
    worker,
)
from evaluation_fixtures.product.fixture import (
    ALL,
    ANSWER,
    ASSIGNED,
    DOWNLOAD,
    drive,
    position,
    propose,
    ready,
    review,
    sections,
    start,
    target,
)
from resolveos.agent.contracts import Limits
from resolveos.auth.passwords import hash_password
from resolveos.core.config import Settings
from resolveos.engineering.views import inspect_run
from resolveos.main import create_app
from resolveos.memory.manager import MemoryManager
from resolveos.persistence.models import Issue, Organization, User
from resolveos.product.contracts import Release, Target
from resolveos.product.governance import disclose
from resolveos.product.tickets import release
from resolveos.sandbox.workspace import digest, snapshot
from tests.conftest import config, ctx
from tests.disposable import maintenance, migrate
from tests.engineering.test_workflow import DASH, alternative

ROOT = Path(".local-tools/ui").resolve()


class Local(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    app_db_password: SecretStr


def local(name: str) -> URL:
    return URL.create(
        "postgresql+asyncpg",
        username="resolveos_app",
        password=Local().app_db_password.get_secret_value(),
        host="127.0.0.1",
        port=int(os.getenv("RESOLVEOS_DEMO_DB_PORT", "5432")),
        database=name,
    )


def configure(org: UUID, folder: Path) -> None:
    os.environ.update(
        RESOLVEOS_GITHUB_ENABLED="false",
        RESOLVEOS_LLM_PROVIDER="disabled",
        RESOLVEOS_ENGINEERING_ORG=str(org),
        RESOLVEOS_ENGINEERING_BASELINE=digest(snapshot()),
        RESOLVEOS_FLOW_ENABLED='["TRACK","REMIND"]',
        RESOLVEOS_FLOW_REMOTE="false",
        RESOLVEOS_FLOW_RESUME="false",
        RESOLVEOS_ARTIFACTS=str(folder / "evidence"),
    )
    os.environ.pop("RESOLVEOS_FLOW_AUTO_ORG", None)


async def productivity(c, url):
    p = await start(c, url)
    await MemoryManager(p.store("admin")).archive.load_crm("operations.md")
    await drive(
        p,
        call("conversation"),
        call(
            "product_edit",
            expected=0,
            reason="Document unknowns",
            sections={"questions": ["Which manual step should change?"]},
        ),
        ask(
            "workflow", "Which manual activity should take less time and what access limits apply?"
        ),
    )
    assert (await p.decide("ANSWER", role="stake", reason=ANSWER)).status_code == 200

    def revision(data):
        report, doc, repo = data["untrusted"]["recent"][-3:]
        stats = report["observation"]["data"]["data"]
        source = data["untrusted"]["human"][0]["message_id"]
        content = sections(
            source,
            doc["id"],
            observed=(report["id"], stats["activity_seconds"]["REPORT_PREPARATION"]),
        )
        content["solution"]["feasibility"]["sources"] = [repo["id"], doc["id"]]
        content["discovery"]["capabilities"]["statement"] = (
            "Authorized users have JSON reporting. Downloadable exports and automatic summaries are unavailable."
        )
        return call(
            "product_edit",
            expected=1,
            reason="Evaluate the reporting pilot",
            sections=content | {"questions": []},
        )

    await drive(
        p,
        call("questions"),
        call("productivity"),
        call("archive", query="Productivity", mode="lexical", policy=True),
        call("repo_metadata"),
        revision,
        review,
    )
    assert (await p.decide()).is_success
    await drive(p, propose, finish)
    ids = await release(
        p.store(),
        Release(**target(await p.view()), plan=(await p.view("plans"))["plans"][0]["plan"]),
    )
    admin = p.store("admin")
    await enroll(c, admin)
    w = worker(c, url)
    assert await w.once()
    for ticket in ids.values():
        await command(admin, "assign", ticket=ticket, expected=1, owner=c.users["engineer"].id)
    await expedite(admin, "TRACK")
    assert await w.once()
    await expedite(admin, "REMIND")
    await worker(c, url, "REMIND").once()
    return p.issue


async def conflict(c, url):
    p = await start(c, url, DOWNLOAD)
    first = await p.message("stake", ALL)
    second = await p.message("admin", ASSIGNED)

    def draft(data):
        content = sections(second, data["untrusted"]["recent"][-1]["id"], download=True)
        content["requirements"]["report"].update(
            statement=ALL, access="expanded", sources=[first, second]
        )
        return call(
            "product_edit",
            expected=0,
            reason="Compare scope",
            sections=content,
            positions=[position(first, "expanded"), position(second)],
        )

    await drive(p, call("repo_metadata"), draft, review, finish)
    assert (await p.view("conflicts"))["conflicts"]
    return p.issue


async def policy_example(store, url):
    from evaluation_fixtures.agent.runner import cases

    _, _, decisions, expected = next(case for case in cases() if case[0] == "C")
    rt = runtime(store, url, *decisions)
    state = await rt.resume(await rt.start())
    classification = state["classification"]
    assert classification["committed"] and classification["label"] == expected
    assert classification["disposition"] == "INTENTIONAL_POLICY_RESTRICTION"
    return state


async def historical(c):
    """Separate reviewed and disputed histories. Delivery and actors are synthetic."""
    from resolveos.memory.sources import Query

    result = {}
    for title, reopen in (("Reviewed reporting guide", False), ("Reopened monthly report", True)):
        store = await report(
            c, title + " needs clear instructions for comparing February receipts."
        )
        await enroll(c, store)

        def member(role="admin", store=store):
            return replace(store, user_id=c.users[role].id)

        await MemoryManager(store).core.initialize()
        approved = await close(member)
        document = (await command(store, "promote", **approved))["document"]
        if reopen:
            await command(
                member("owner"), "reopen", "A new month still has an unexplained difference"
            )
        hits = (await MemoryManager(store).search(Query(query="February", mode="lexical"))).hits
        assert any(hit.parent == document for hit in hits) == (not reopen)
        result[title] = store.issue_id
    return result


async def seed(url, folder):
    from sample_crm import diagnose

    port = int(os.getenv("RESOLVEOS_DEMO_CRM_PORT", "8100"))
    diagnose.BASE = f"http://127.0.0.1:{port}/api/v1/"
    pw = secrets.token_urlsafe(26)
    async with asynccontextmanager(ctx.__wrapped__)(
        url, config.__wrapped__(), hash_password(pw), pw
    ) as c:
        configure(c.org.id, folder)
        names = {
            "admin": "Maya Chen",
            "engineer": "Theo Martin",
            "owner": "Anika Rao",
            "stake": "Nadia Ellis",
            "peer": "Sam Reed",
            "outside": "Jordan Park",
        }
        accounts = {}
        async with c.db.begin() as db:
            await db.execute(
                update(Organization)
                .where(Organization.id == c.org.id)
                .values(name="Northstar Collections")
            )
            for k, name in names.items():
                email = k + "@studio.example.org"
                password = secrets.token_urlsafe(22)
                accounts[k] = dict(email=email, password=password)
                await db.execute(
                    update(User)
                    .where(User.id == c.users[k].id)
                    .values(full_name=name, email=email, password_hash=hash_password(password))
                )
        print("Preparing controlled product records", flush=True)
        ids = {}
        ids["Improve agent productivity"] = await productivity(c, url)
        ids["Customer download access"] = await conflict(c, url)
        for reviewer in ("admin", "stake"):
            p = await start(c, url, "Reduce time spent on weekly reporting.", reviewer)
            await ready(p)
            if reviewer == "stake":
                await disclose(p.store(), Target(**target(await p.view())))
            ids[
                "Weekly reporting pilot · "
                + ("Operations" if reviewer == "admin" else "Service team")
            ] = p.issue
        delivery = await report(
            c, "The reporting guide is unclear. How can I reproduce the selected period totals?"
        )
        await enroll(c, delivery)
        await verify(delivery)
        ids["Validate the reporting guide"] = delivery.issue_id
        question = await report(
            c, "My report and the collections dashboard show different totals. Can you investigate?"
        )
        rt = runtime(question, url, call("conversation"), ask())
        state = await rt.resume(await rt.start())
        assert state["status"] == "WAITING_FOR_INPUT", state["status"]
        ids["Reconcile weekly totals"] = question.issue_id
        print("Executing protected Docker recovery", flush=True)
        before = snapshot()
        eng = await report(
            c,
            "The dashboard total looks higher than settled collections. Investigate the payment aggregation for the selected period.",
        )
        rt = runtime(eng, url, *alternative())
        rid = await rt.start(engineering=DASH, limits=Limits(calls=14, tools=12, seconds=360))
        await rt.resume(rid)
        detail = await inspect_run(eng, rid)
        outcomes = [r["assessment"]["outcome"] for r in detail["receipts"]]
        print("Protected receipts", outcomes, detail["status"], flush=True)
        assert (
            outcomes == ["REPRODUCED", "FAILED", "PASSED"]
            and detail["attempts"][-1]["verified"]
            and snapshot() == before
        )
        ids["Collection dashboard discrepancy"] = eng.issue_id
        from evaluation_fixtures.agent.runner import POLICY

        policy = await report(c, POLICY)
        await policy_example(policy, url)
        ids["Evening calling restrictions"] = policy.issue_id
        ids.update(await historical(c))
        async with c.db.begin() as db:
            for title, ref in ids.items():
                await db.execute(
                    update(Issue)
                    .where(Issue.organization_id == c.org.id, Issue.id == ref)
                    .values(title=title)
                )
        with (folder / "accounts.json").open("x") as f:
            json.dump(accounts, f, indent=2)
        return dict(org=c.org.id, issues=ids)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["create-demo", "api", "worker"])
    parser.add_argument("--instance", choices=["studio", "preview"], default="studio")
    args = parser.parse_args()
    folder = ROOT / args.instance
    file = folder / "instance.json"
    if args.mode == "create-demo":
        from evaluation_fixtures.guard.recovery import Owner

        if file.exists() or (folder / "accounts.json").exists():
            raise SystemExit("Demo already exists. Reuse it or select a fresh instance.")
        folder.mkdir(parents=True, exist_ok=True)
        name = "resolveos_ui_" + secrets.token_hex(8)
        owner = local("postgres").set(
            username="resolveos_owner", password=Owner().postgres_password.get_secret_value()
        )
        asyncio.run(maintenance(owner, f'CREATE DATABASE "{name}"'))
        owner = owner.set(database=name)
        asyncio.run(
            maintenance(
                owner,
                "REVOKE CREATE ON SCHEMA public FROM PUBLIC; GRANT USAGE ON SCHEMA public TO resolveos_app",
            )
        )
        url = owner.render_as_string(hide_password=False)
        migrate(url, "upgrade", "head")
        info = asyncio.run(seed(url, folder))
        with file.open("x") as f:
            json.dump(info | dict(name=name), f, default=str)
        print("Created", name, folder)
        return
    info = json.loads(file.read_text())
    if not info["name"].startswith("resolveos_ui_") or not info["name"].isidentifier():
        raise SystemExit("Invalid demo database")
    org = UUID(info["org"])
    configure(org, folder)
    url = local(info["name"]).render_as_string(hide_password=False)
    if args.mode == "worker":
        from resolveos.flow.__main__ import main as worker_main

        os.environ["DATABASE_URL"] = url
        asyncio.run(
            worker_main(
                argparse.Namespace(
                    org=org, serve=True, once=False, drain=False, command=False, view=None
                )
            )
        )
    else:
        settings = Settings(
            database_url=url, jwt_secret=secrets.token_hex(32), jwt_minutes=60, debug=False
        )
        uvicorn.run(
            create_app(settings),
            host="127.0.0.1",
            port=int(os.getenv("RESOLVEOS_DEMO_API_PORT", "8000")),
            access_log=False,
            proxy_headers=False,
        )


if __name__ == "__main__":
    main()
