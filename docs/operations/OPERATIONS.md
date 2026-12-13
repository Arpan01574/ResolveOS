# ResolveGuard operator guide

[Documentation](../README.md) · [Security and operations](../README.md#security-and-operations)

For a presentation use the [role guide](../guides/BROWSER_GUIDE.md). The quick launcher runs a temporary API and browser UI. Use the [three-terminal setup](../guides/INSTALLATION.md#start-three-terminals-in-the-same-checkout) when the demonstration needs a tracking worker. A signed-in dashboard alone cannot establish worker health.

Use one trusted Windows or Linux host, Python 3.12, uv 0.10.12, Git and a Linux Docker Engine with Compose. Work from the checkout root. The local API and PostgreSQL ports bind to loopback. A disposable evaluation uses independent credentials, test database ports and storage. Native engineering execution requires an explicitly enrolled synthetic checkout and local Docker access. No credentials or authority for live reasoning, remote polling or publication are implied by installation.

## PowerShell startup

For an untouched trusted clone, generate new credentials once. Skip both generators if the corresponding ignored files already exist. They use exclusive creation. The main generator needs the tracked names-only template. Its deletion in the original worktree belongs to the user and remains intact.

~~~powershell
uv sync --locked --group semantic
uv lock --check
uv run --locked --group semantic python scripts/dev_env.py
uv run --locked --group semantic python scripts/crm_env.py
docker compose --profile test --profile tools config --quiet
docker compose --env-file .env.crm -f compose.crm.yaml --profile test --profile tools --profile build config --quiet
docker compose build api
docker compose up -d --wait db
docker compose run --rm -T migrate
docker compose run --rm -T migrate alembic check
docker compose up -d --wait api
uv run --locked --group semantic python -m resolveos.memory prepare
Invoke-RestMethod http://127.0.0.1:8000/health/live
Invoke-RestMethod http://127.0.0.1:8000/health/ready
uv run --locked --group semantic python -m resolveos.ops health
~~~

Use the same project name for every command if using -p. Startup requires a strong JWT secret and an asyncpg database URL. The application uses resolveos_app. Only migrations, provisioning and trusted maintenance use the owner. Keep the Docker socket, host filesystem, publication secrets and provider credentials away from the API container. Never put a key in a template. Keep Compose local, with no forwarded-header trust. A separate deployment requires a trusted TLS endpoint, origin controls, rate enforcement and a credential store. See [development](../engineering/DEVELOPMENT.md) for provisioning and [the runbook](../guides/DEMO_RUNBOOK.md) for CollectCRM setup.

## Tracking and diagnosis

After provisioning, use actual IDs from the authenticated profile. The native CLI is a trusted workstation tool. Possession of the database configuration is a privileged boundary. Admin UUIDs select an active actor, with no password challenge at the CLI. Remote clients must authenticate to the API.

~~~powershell
$org = Read-Host 'Organization UUID'
$admin = Read-Host 'Administrator UUID'
$issue = Read-Host 'Enrolled issue UUID'
$env:RESOLVEOS_FLOW_ENABLED = '["TRACK","REMIND"]'
$env:RESOLVEOS_LLM_PROVIDER = 'disabled'
$env:RESOLVEOS_GITHUB_ENABLED = 'false'
uv run --locked python -m resolveos.ops check --org $org
uv run --locked python -m resolveos.flow --org $org --once --limit 1
uv run --locked python -m resolveos.flow --org $org --drain --limit 5
uv run --locked python -m resolveos.ops jobs --org $org --actor $admin
uv run --locked python -m resolveos.ops metrics --org $org --actor $admin
uv run --locked python -m resolveos.flow --org $org --actor $admin --issue $issue --view jobs
uv run --locked python -m resolveos.flow --org $org --actor $admin --issue $issue --view attempts
uv run --locked python -m resolveos.flow --org $org --actor $admin --issue $issue --view dead
uv run --locked python -m resolveos.ops retention --org $org --actor $admin --dry-run
uv run --locked python -m resolveos.flow --org $org --serve
~~~

The native config check parses runtime and worker limits, checks role expectations, storage capacity and configured baseline, and summarizes optional settings without echoing secrets. Use process environment for worker limits. Readiness checks mapped columns, vector and revision 0007 with a four-second database deadline. Liveness checks the API process. Native health separately checks local CRM readiness, the Docker server OS and pinned embedding file digests. Missing optional services should not take down issue history. The API reports unprobed native functions explicitly. File presence in metrics is a size check. Campaign headroom is a read-only snapshot of a configured ledger and never authorizes an operation. A disabled or unavailable campaign means keep deterministic tracking only.

## Interpreting observations

GET `/api/v1/organizations/{organization_id}/operations` requires organization administration. The counts are database snapshots grouped by status or outcome. Notice and blocker counts mean unread and unresolved. Queue statistics distinguish eligible, scheduled and expired running leases, and carry historical mean claim delay and success duration. Worker observations show a session UUID, allowed job kinds, active count, session failures, last beat and availability. The most recent 50 are returned with running sessions first. A session is stale after three observation intervals with a minimum of two seconds. The observation interval is the lesser of the configured heartbeat and ten seconds. A pulse never authorizes a write. Short jobs can occur entirely between pulses. last_remote_change records the last changed remote observation. Connectivity between polls is unknown.

http_process covers only requests that passed membership checks, counted after response construction. Counters are local to one application instance, bounded to 128 recently used organizations and reset on restart. Duration is cumulative milliseconds. Global login denials remain in redacted request logs to avoid cross-tenant inference. Request logs include the generated ID, route template, status, duration, failure code and exception class. Operator logs and durable scoped journals add internal identifiers and transitions. Protect and rotate the operator sink. Never use query strings, raw exceptions, tool payloads, model reasoning, source, JWTs or headers as telemetry. Business audit rows are separate.

## Limits and recovery

| Setting | Default | Behavior |
|---|---|---|
| REQUEST_BYTES and READ_SECONDS | 524288 and 10 | Bound declared and streamed input before parsing |
| HTTP_CONCURRENCY and LOGIN_CONCURRENCY | 32 and 2 | Reject excess work with 429 per process |
| POOL_SIZE | 5 | API pool without overflow, five-second checkout wait |
| RESOLVEOS_FLOW_ACTIVE_RUNS | 64 | Organization-wide including human waits |
| RESOLVEOS_FLOW_BACKLOG | 1000 | Pending, retry and running jobs, plus a tracking reserve of 10 percent with minimum one |
| RESOLVEOS_FLOW_CONCURRENCY | 2 | Per worker process, range 1 through 8 |
| RESOLVEOS_FLOW_LEASE and RESOLVEOS_FLOW_HEARTBEAT | 90 and 20 seconds | Renew independently of the process pulse |
| RESOLVEOS_FLOW_TIMEOUT and RESOLVEOS_FLOW_GRACE | 180 and 30 seconds | Bound a job and allow a stop grace period |
| RESOLVEOS_FLOW_ATTEMPTS and RESOLVEOS_FLOW_MAXIMUM | 3 and 3 | Bound attempts and reminder ordinals per blocker |
| RESOLVEOS_STORAGE_MIB | 1024 | [Artifact admission and retention](../security/RETENTION.md) |

The queue orders due jobs by priority, due time and id using skip-locked claims within one organization. A continuous stream of higher priorities can delay low-priority polls. Future reminders are healthy. Check expired leases and the attempts journal before intervention. Reclaim uses the generation fence. Replayed or cancelled outcomes cannot authorize a late write. A dead letter requires admin review. Use the [worker guide](WORKER_OPERATIONS.md) for recovery, cancellation and escalation. Never redispatch an unknown write. Verify the exact receipt, candidate, base, branch, review and remote observation manually. Missing access or a missing response leaves the outcome unknown. Preserve newer usage, disabled integrations and all previous decisions after restoration. See [recovery](BACKUP_AND_RECOVERY.md).

Use Ctrl+C to stop a native server. Stop admission, drain or interrupt workers, then stop the API and databases. Preserve data volumes in ordinary operation.

~~~powershell
docker compose stop api db
docker compose --env-file .env.crm -f compose.crm.yaml stop crm crm-db
~~~

## Verification

Use separate test services and a new scratch root writable by the operator. Do not point tests at a development artifact directory. Build the three CRM images before the protected commands. The recovery drill has additional isolation requirements in [backup and recovery](BACKUP_AND_RECOVERY.md).

~~~powershell
$env:RESOLVEOS_ARTIFACTS = Join-Path $env:TEMP ('guard-' + [guid]::NewGuid().ToString('N'))
docker compose up -d --wait test-db
docker compose --env-file .env.crm -f compose.crm.yaml up -d --wait crm-test-db
docker compose --env-file .env.crm -f compose.crm.yaml build crm runner evaluator
uv run --locked --group semantic python -m evaluation_fixtures.guard.runner
uv run --locked --group semantic python -m evaluation_fixtures.guard.performance
uv run --locked --group semantic pytest tests/guard/test_envelopes.py -s
uv run --locked --group semantic python -m evaluation_fixtures.crm.evaluate
uv run --locked --group semantic python -m evaluation_fixtures.engineering.runner --docker
uv run --locked --group semantic python -m evaluation_fixtures.guard.binding
uv run --locked --group semantic python -m evaluation_fixtures.guard.output
uv run --locked --group semantic pytest -q -ra
~~~
