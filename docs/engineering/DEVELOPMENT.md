# Development

[Documentation](../README.md) · [Project overview](../../README.md)

For presentation changes, use the [Studio checks](../guides/INSTALLATION.md#present-the-existing-studio) and [role walkthrough](../guides/BROWSER_GUIDE.md). Keep raw captures and browser profiles outside the checkout. When a recording changes, refresh both the captioned MP4 and its inline WebP fallback in the [README](../../README.md#demo-videos). The [offline player](../assets/demo/index.html) uses the same MP4s.

## Local files

Ruff, Mypy and pytest write to separate directories under `.local-tools/cache/`.
ResolveBench isolates each disposable test run in `.local-tools/cache/bench/`.
Only clear inactive test and tool caches. Preserve `.local-tools/artifacts/`,
the demo accounts under `.local-tools/ui/`, and all provider accounting and
backups under `.resolve_cache/`. Existing sandbox installations can follow the
[migration instructions](../security/SANDBOX.md). Keep credentials in the ignored
`.env` and `.env.crm` files and dependencies in `.venv/`.

## Development workflow

Use [ResolveGuard operations](../operations/OPERATIONS.md) for the current empty-install
sequence and [recovery](../operations/BACKUP_AND_RECOVERY.md) for the isolated PostgreSQL drill.
Schema 0007 is required. Use a fresh writable artifact root when validating a
clone. A trusted developer can regenerate the reviewed tool manifest with
`uv run --locked python -m evaluation_fixtures.guard.inventory`. Review every
authority change and its tests before accepting a new inventory.

Run Alembic to head before starting the application. Run
`uv run --locked --group semantic pytest -q -ra` against the two local
test clusters. The [ResolveFlow runner](../operations/WORKER_OPERATIONS.md) executes
`uv run --locked --group semantic python -m evaluation_fixtures.flow.runner`.
It deliberately terminates fixture processes on disposable databases.
Keep the operator worker separate from the API and do not enable a model
campaign for CI.

Follow the [PowerShell runbook](../guides/DEMO_RUNBOOK.md) for a local clone,
both database pairs, native workers and Docker. The additional command
`uv run --locked --group semantic python -m evaluation_fixtures.engineering.restart --docker`
deliberately exits child workers. Run it only with disposable PostgreSQL
and a trusted Docker host. Expect seven interrupted stages and one final
inspection. Use [the audit](../FINAL_EVALUATION.md) to distinguish
local workflow checks from a hosted CI run.

Use the current schema for [engineering work](REPAIR_WORKFLOW.md).
Use the disposable PostgreSQL test services described below. The default
engineering evaluation needs no hosted credential. The Docker mode uses
the real protected controller and requires locally built CRM images.

```powershell
uv run --locked python -m evaluation_fixtures.engineering.runner
uv run --locked python -m evaluation_fixtures.engineering.runner --docker
```

Follow the [fresh setup](../../README.md) from the Git root. uv manages .venv
and selects Python 3.12. For an existing setup run `uv sync --locked`.
Use `uv add` or `uv add --dev` after reviewing a dependency and commit
pyproject.toml and uv.lock together. The uv_build backend is pinned to match
the development toolchain. Upgrade one dependency at a time with
`uv lock --upgrade-package NAME` and review the resulting diff.

## Operation

Run `docker compose run --rm migrate` before starting the API after schema
changes. For a native PostgreSQL installation set DATABASE_URL to a migration
role using postgresql+asyncpg, then run `uv run alembic upgrade head` and
`uv run alembic check`. Switch to the runtime role before serving. The
development .env points to the limited role. Compose overrides this for migrate.

Replace ORG_UUID with the printed UUID. Use create-user once per email,
then add-member for a different organization. Neither operation changes an
existing membership or account password.

```sh
docker compose run --rm migrate resolveos create-user --organization-id ORG_UUID --email reporter@example.org --full-name Reporter --role REQUESTER
docker compose run --rm migrate resolveos add-member --organization-id ORG_UUID --email existing@example.org --role STAKEHOLDER
```

Operator commands also work via `uv run resolveos` with an authorized
DATABASE_URL. The bootstrap command creates the organization and a new
administrator together. Provision only with a terminal that supports hidden
input. Use a dedicated secrets manager outside local development.

## Checks

```sh
uv run ruff format .
uv run ruff check .
uv run ruff format --check .
uv run mypy src/resolveos sample_crm/collection_crm sample_crm/diagnose.py
uv run pytest -m "not integration"
docker compose up -d --wait test-db
docker compose --env-file .env.crm -f compose.crm.yaml up -d --wait crm-test-db
uv run pytest -m integration
uv run pytest tests/security
uv run pytest tests/integration/test_smoke.py
docker compose stop test-db
docker compose --env-file .env.crm -f compose.crm.yaml stop crm-test-db
```

The last two pytest commands select subsets. Generate .env.crm once as
documented in [CRM.md](CRM.md). CRM integration uses its own isolated
crm_owner cluster on loopback port 55433. Start both test services for the
cross-cluster identity check. Run the [container evaluation](DEFECT_ENVIRONMENT.md)
separately. ResolveOS database tests connect only as
resolveos_test on 127.0.0.1 port 55432 via TEST_DB_PASSWORD. They create
random databases and drop only databases they created. Arbitrary database
URLs cannot select a test target. A missing server or bad credentials fail
the run. Reserve that port for a disposable pgvector cluster with CREATEDB
and extension privileges. Never forward the port to another environment.
The Compose test data directory uses tmpfs. Run database tests serially
because the failure tests deliberately change constraints inside that suite.
The smoke test starts two real API processes sequentially on loopback.

## Changes

Add typed code in src/resolveos. Keep route schemas explicit, queries tenant
scoped and mutations transactional. Register routes in api/router.py.
After editing models, start from a disposable up-to-date development schema
and use `uv run alembic revision --autogenerate -m "description"` with
operator credentials. Review generated defaults, checks, indexes, grants,
upgrade and downgrade paths. Run the migration cycle test and update its
expected revision and schema assertions. Never downgrade shared data.
Review staged diffs for secrets and commit cohesive changes with descriptive
subjects. Update the affected guides, tests and evaluation notes when behavior changes.

## ResolveCore checks

See [execution](AGENT_EXECUTION.md) for native and container database setup,
[provider configuration](../intelligence/LLM_CONFIGURATION.md) for optional inference and
[agent evaluation](../evaluation/AGENT_EVALUATION.md) for scenario commands. The ordinary
suite uses private test databases on 55432 and 55433. It needs no provider
key. Run from the project root so optional CRM modules are available.

```powershell
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy src/resolveos sample_crm/collection_crm sample_crm/diagnose.py
uv run --locked pytest -ra
uv run --locked python -m evaluation_fixtures.agent.runner
uv run --locked --group semantic python -m evaluation_fixtures.agent.retrieval
```

The integration suite includes a destructive migration cycle confined to
fresh databases, real checkpoint reads and writes as the limited role and
two separate Python processes for interrupt recovery. Never reuse a shared
database for these tests. A standalone application wheel can import the API
without CollectCRM. Run the diagnostic commands in a trusted checkout.
