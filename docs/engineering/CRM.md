# CollectCRM operator guide

[Documentation](../README.md) · [Development](DEVELOPMENT.md)

CollectCRM is a separate FastAPI application for fictional collections operations.
Nothing leaves the simulator to contact a customer, dial a phone or move money.
Run commands at the repository root using the same Python 3.12 lockfile as ResolveOS.
The CRM Compose project is independent of the ResolveOS project.

## Start

```powershell
uv sync --locked
uv run python scripts/crm_env.py
docker compose --env-file .env.crm -f compose.crm.yaml up -d --wait crm-db
docker compose --env-file .env.crm -f compose.crm.yaml build crm
docker compose --env-file .env.crm -f compose.crm.yaml run --rm crm-admin migrate
docker compose --env-file .env.crm -f compose.crm.yaml run --rm crm-admin seed
docker compose --env-file .env.crm -f compose.crm.yaml up -d --wait crm
```

Skip generation when .env.crm exists. Keep its four random credentials private.
Only the first initialization sets database passwords. Never overwrite a working
configuration to rotate roles. If running Python locally instead, start crm-db
then run the following in place of the three container application commands.

```powershell
uv run python -m sample_crm.collection_crm migrate
uv run python -m sample_crm.collection_crm seed
uv run python -m sample_crm.collection_crm serve
```

The UI at http://127.0.0.1:8100/docs uses X-CRM-Key. Only health and API
documentation are public. Use a private machine with trusted operators.
The API key is shared across the demo and gives access to all synthetic data.
ResolveOS tokens have no authority here.

## Business records

* agents have UUIDs and unique employee codes. customers have unique codes,
  assigned agents, account status and outstanding paise.
* payments reference agents and customers. Each positive INR amount has a
  unique transaction reference and a controlled status. A refund replaces
  the original status. No partial reversals or ledger accounting.
* calls record allowed and denied attempts, assignments, timestamps, outcomes,
  duration and the policy version used. New permitted simulations record no answer.
* activities store time per task. policies store approved versions, effective
  timestamps, local hours, authority and business zone.

Defaults generate 12 agents, 240 customers, 1,500 generated payments, 600 calls,
1,500 activities, nine fixed payments for boundary and status checks and one approved policy.
UUIDs and business values repeat for the same seed. Creation timestamps reflect
the database load. The seed command accepts --seed, --agents, --customers,
--payments, --calls and --activities. Repeating it preserves existing IDs. Use
a fresh disposable database for different parameters. No reset flag is offered.

## API and diagnostics

See the [API index](../../sample_crm/README.md), [approved handbook](../../sample_crm/business_docs/operations.md)
and [unresolved stakeholder statements](../../sample_crm/business_docs/requests.md).
Reports use local midnight dates, end exclusive. Amounts are integer paise.
Query the demo from a development environment without placing keys on the command line.

Choose a reporting day with seeded payments. The end date is exclusive.

```powershell
$start = Read-Host 'Reporting day (YYYY-MM-DD)'
$end = [datetime]::ParseExact($start, 'yyyy-MM-dd', [cultureinfo]::InvariantCulture).AddDays(1).ToString('yyyy-MM-dd')
uv run python -m sample_crm.diagnose dashboard --start $start --end $end
uv run python -m sample_crm.diagnose payments --start $start --end $end
uv run python -m sample_crm.diagnose audit --start $start --end $end
uv run python -m sample_crm.diagnose policies
uv run python -m sample_crm.diagnose eligibility --at "${start}T19:00:00+05:30"
uv run python -m sample_crm.diagnose productivity
uv run python -m sample_crm.diagnose logs --request-id REQUEST_UUID
```

Replace REQUEST_UUID with the response correlation ID. The diagnostic client
uses fixed loopback routes, no redirects, an eight-second deadline and a
64 KiB response ceiling. audit runs a named read-only PostgreSQL query with
four groups and a four-second statement limit. It accepts an optional --agent-id.
All HTTP operations log JSON to stdout. A 500-event per-process ring exposes
the latest 25 events by default, at most 100. Filter /api/v1/diagnostics/logs
by request_id, operation, level, since and until. The ring resets on restart.

crm_owner provisions and migrates the independent collectcrm database on port
55434 through sample_crm/alembic.ini and crm_revision. crm_api may read and
insert simulated calls. crm_diagnostic has SELECT only. The disposable test
service runs on port 55433. Test migrations downgrade only freshly generated
collectcrm_UUID databases. Stop with
`docker compose --env-file .env.crm -f compose.crm.yaml --profile test down`.
Development volumes persist.
