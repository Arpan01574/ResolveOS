# Running ResolveFlow

[Documentation](../README.md) · [Security and operations](../README.md#security-and-operations)

**Before dispatch**, open Operations and compare source, schema, provider, profile, campaign and the worker policy suffix. A tracking worker cannot resume metered work. Retire incompatible scoped workers before restarting. For a paused, proven unsent decision, use the existing audited recovery action. It rechecks owner, versions, evidence freshness, policy, ledger and the pending action before continuation. A sent or uncertain request requires reconciliation. A permanent allocation stop requires eligible authority. [Recovery requirements](../intelligence/LLM_CONFIGURATION.md#linked-investigation-recovery-and-independent-checks)

[ResolveGuard operations](OPERATIONS.md) documents worker sessions and the
admin metrics view introduced with migration 0007. Use jobs and metrics to
distinguish a stopped or stale process from an expired lease. An idle process
can be healthy. Jobs scheduled for the future require no replay. Check the
[recovery sequence](BACKUP_AND_RECOVERY.md) before enabling restored workers.

Use a private PowerShell terminal in the repository on a trusted development
host. The CLI takes explicit identities because it is a database operator
interface. Use bearer-authenticated HTTP for end users. Start with the
[demo runbook](../guides/DEMO_RUNBOOK.md) for bootstrap and a synthetic issue. Use a
fresh local installation with unused loopback ports. Keep credentials in
ignored files. Never reset a provider ledger.

## Start the services

```powershell
uv sync --locked --group semantic
if (!(Test-Path .env)) { uv run --locked python scripts/dev_env.py }
if (!(Test-Path .env.crm)) { uv run --locked python scripts/crm_env.py }
docker compose up -d --wait db test-db
docker compose --env-file .env.crm -f compose.crm.yaml up -d --wait crm-test-db
docker compose build api
docker compose run --rm migrate
docker compose run --rm migrate alembic check
docker compose up -d --wait api
Invoke-RestMethod http://127.0.0.1:8000/health/ready
uv run --locked --group semantic python -m evaluation_fixtures.flow.runner
```

For native access configure DATABASE_URL to the matching local asyncpg
runtime account. Never give the worker the migration owner account. Export
workflow settings in the process environment. Set the API intake policy in
the API process too if using opt-in automatic enrollment. The default
Compose API does not forward the host's workflow environment.

```powershell
$org = Read-Host 'Organization UUID'
$admin = Read-Host 'Active administrator UUID'
$requester = Read-Host 'Original reporter UUID'
$issue = Read-Host 'New synthetic issue UUID'
$flow = @('run','--locked','--group','semantic','python','-m','resolveos.flow')
$scope = @('--org',$org,'--issue',$issue,'--actor',$admin)
$reporter = @('--org',$org,'--issue',$issue,'--actor',$requester)
$env:RESOLVEOS_FLOW_WORKER = 'demo-1'
$env:RESOLVEOS_FLOW_ENABLED = '["TRACK","REMIND"]'
$env:RESOLVEOS_FLOW_RESUME = 'false'
$env:RESOLVEOS_FLOW_REMOTE = 'false'
function Invoke-ResolveFlowCommand([hashtable]$Data, [string[]]$Identity = $scope) {
    $response = $Data | ConvertTo-Json -Depth 10 -Compress | uv @flow @Identity --command
    if ($LASTEXITCODE) { throw 'ResolveFlow command rejected' }
    $response | ConvertFrom-Json
}
Invoke-ResolveFlowCommand @{action='enroll';owner=$admin;reason='Synthetic assignment'}
uv @flow --org $org --once --limit 1
uv @flow --org $org --drain --limit 20
uv @flow @scope --view progress
uv @flow @scope --view tickets
uv @flow @scope --view blockers
uv @flow @scope --view followups
uv @flow @scope --view jobs
uv @flow @scope --view attempts
uv @flow @scope --view dead
uv @flow @scope --view history
uv @flow @scope --view links
uv @flow @scope --view remote
uv @flow @reporter --view notifications
```

Use `uv @flow --org $org --serve` in a terminal with the same settings for
continuous polling. Ctrl+C stops new claims and gives the current batch a
grace period. Remaining operations are cancelled locally and recoverable
leases expire. A blocking driver or network call can outlive local cancellation.
Check attempts before restarting an operator action. The processed count
measures claimed work including failures. Read the job state for success.

## Controlled operational example

Use only a disposable operational report with the above participants. This
exercise labels an illustrative digest and human judgments as synthetic.
For an actual workflow supply the real artifact hash and independently
reviewed evidence. Never use this exercise to certify a deployment.

```powershell
$t = Invoke-ResolveFlowCommand @{action='target';kind='OPERATIONAL';expected='Explain report';observed='Unclear totals';population='Readers';scope='Report legend';reason='Synthetic lab'}
$identity = @{target=$t.target;environment='synthetic';artifact=('f' * 64)}
$receipt = Invoke-ResolveFlowCommand ($identity + @{action='attest';purpose='delivery';reason='Synthetic demonstration receipt'})
$d = Invoke-ResolveFlowCommand ($identity + @{action='deliver';evidence=$receipt.evidence;reason='Synthetic lab only'})
$proof = Invoke-ResolveFlowCommand ($identity + @{action='attest';purpose='expected';reason='Compared the legend with the synthetic report'})
$check = @{method='Manual reproduction';outcome='PASSED';evidence=$proof.evidence}
$v = Invoke-ResolveFlowCommand @{action='validate';binding=$d.binding;checks=@{expected=$check};reason='Synthetic reproduction'}
uv @flow @reporter --view validation
Invoke-ResolveFlowCommand @{action='respond';binding=$d.binding;request=$v.request;outcome='RESOLVED';reason='Synthetic reporter confirmation'} $reporter
uv @flow @scope --view validation
$closure = Invoke-ResolveFlowCommand @{action='close';reason='Synthetic report confirmed'}
uv @flow @scope --view lessons
Invoke-ResolveFlowCommand @{action='reopen';reason='Synthetic recurrence in a later period'} $reporter
uv @flow @scope --view history
```

## Job policy and recovery

The due query uses PostgreSQL time, priority, due time and ID with
`FOR UPDATE SKIP LOCKED`. Claims and heartbeats are short transactions.
Each claim increments the generation. Domain writes check tenant, issue,
actor, kind, worker, generation, state and nonexpired lease. Graph writes
check the lease again inside the transaction. Local effects and completion
commit together for tracking and reminders. Graph steps have their own
journal and checkpoints. A crash after a reservation can produce an unknown
outcome and escalation. Local fencing cannot recall a dispatched operation.

| Job in priority order | Trigger and authority |
| --- | --- |
| RESUME | Explicit dispatch of an existing runnable run or a bound human response. Reuses the original actor and thread. Requires fresh authority and matching authorized campaign for live work. Legacy repair runs are excluded. Only a separately confirmed specialist segment carrying a matching issue, campaign and coverage stamp can use the new worker route. See [the final runbook](../guides/INSTALLATION.md#authorized-operation). |
| REMIND | Due blocker and ordinal. Reconcile first, check recipient and suppress obsolete work. Successful reminders schedule the next ordinal within the cap. |
| TRACK | Enrollment, relevant changes and successful periodic checks. Loads current work and schedules a successor. |
| POLL | Explicit watch of an existing authorized published run. Checks publisher, target and approval before GET and before recording changes. Open pulls schedule another poll. |

Transient failures use bounded exponential backoff with jitter. A GitHub
Retry-After above the ceiling pauses the job. Authorization failures and
uncertain agent effects require inspection. Exhaustion dead-letters repeatable
work. Failed jobs retain attempt records. Recovery cancels the old projection
and creates a new referenced job. Permissions are checked again on execution.
An unknown outcome or changed campaign cannot be replayed by this command.
Stopping an issue cancels eligible scheduled work. Check running agents
separately when escalating.

```powershell
$job = Read-Host 'Reviewed dead-letter job UUID'
Invoke-ResolveFlowCommand @{action='recover';ref=$job;reason='Operator verified repeatability and corrected the dependency'}
$other = Read-Host 'Different job UUID to cancel'
Invoke-ResolveFlowCommand @{action='cancel_job';ref=$other;reason='Operator cancelled this operation'}
$agent = @('run','--locked','--group','semantic','python','-m','resolveos.agent')
$run = Read-Host 'Run UUID owned by the chosen actor'
uv @agent inspect @scope $run
uv @agent events @scope $run
```

For a pending question use `uv @agent respond @scope $run $interrupt` with
the real interrupt UUID and authorized respondent. Use
`uv @agent cancel @scope $run` for cancellation. Manual
`uv @agent resume @scope $run` requires the original actor, no conflicting
worker and separate authorization for any model use. See [agent execution](../engineering/AGENT_EXECUTION.md).
Admin commands `dispatch` and `watch` use a run UUID as `ref`. Never
dispatch live work under an exhausted campaign.

## Settings

All names below take the prefix `RESOLVEOS_FLOW_`. Intervals are seconds.
Supply ENABLED as a JSON list. The worker starts only by explicit command.

| Name | Default | Effect |
| --- | --- | --- |
| AUTO_ORG | unset | Optional single organization UUID for unassigned intake |
| WORKER, ENABLED | local, all four kinds | Worker label and eligible kinds |
| CONCURRENCY, POLL | 2, 3 | Maximum jobs per batch and idle delay |
| LEASE, HEARTBEAT | 90, 20 | Heartbeat must be shorter than lease |
| ATTEMPTS, BACKOFF, CEILING | 3, 15, 900 | Bounded retries with initial window and maximum |
| TIMEOUT, GRACE | 180, 30 | Per-job limit and shutdown grace |
| TRACKING | 3600 | Next routine tracking or open PR poll |
| REMINDER, VALIDATION_REMINDER, MAXIMUM | 86400, 172800, 3 | Ordinary and validation intervals and per-blocker cap |
| REMOTE | false | Polling needs dedicated existing GitHub destination credentials and publisher |
| RESUME, CAMPAIGN | false, unset | Live reasoning additionally needs the existing authorized synthetic Free profile, matching recorded campaign, shared ledger and budgets |

Use TRACK and REMIND for the least-privileged process. They require no
model key, GitHub token, CRM login or Docker socket. The optional reasoning
profile needs only explicitly delegated tools and applicable CRM access.
The existing trusted engineering controller remains separate. Deployment
must isolate credentials and use a single shared accounting host.

## HTTP

Under `/api/v1/organizations/{organization_id}`, use GET and POST
`/issues/{issue_id}/flow` for views and typed commands, GET
`/notifications` for the caller's inbox and POST
`/notifications/{notice_id}/read` to mark a notice read. Use `view`,
`offset` and `limit` for issue views. Job administration is admin-only.
Use local OpenAPI for the discriminated command bodies. Never take the
operator CLI's actor flag from an HTTP client.
