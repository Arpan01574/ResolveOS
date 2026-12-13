# ResolveOS demonstration runbook

Start with the [final local runbook](INSTALLATION.md) and [timed browser demonstration](EVALUATION_GUIDE.md#video-chapters). The commands below remain available for subsystem inspection.

For a browser demonstration use [the frontend guide](FRONTEND_GUIDE.md).
Start the dedicated studio database, restricted API, tracking worker and NiceGUI
process. Use the four synthetic roles. Keep the preview instance for browser tests.
The [evaluation inventory](../evaluation/UI_EVALUATION.md) records actual screenshots and measured latency.

For reliability checks use [operations](../operations/OPERATIONS.md) to start and inspect the system,
then run [the guard evaluation](../evaluation/RELIABILITY_EVALUATION.md). Keep the provider
disabled and use disposable resources for the [recovery drill](../operations/BACKUP_AND_RECOVERY.md).
The canonical schema head is 0007. Use a private scratch path for Docker
verification. Never point a retention exercise at shared workspaces.

For ownership follow [the native worker exercise](../operations/WORKER_OPERATIONS.md)
after steps 1 and 2. Use an independent synthetic issue. The exercise
includes actual enrollment, job inspection, human attestation, closure
and reopening. [Measured results](../evaluation/OWNERSHIP_EVALUATION.md) separate these
workflow contracts from provider inference and deployment.

For product work use [the PRD workflow](../product/PRD_WORKFLOW.md) after preparing the
two disposable test servers in step 1. Run
`uv run --locked --group semantic python -m evaluation_fixtures.product.runner`.
Read [the sample result](../evaluation/PRODUCT_EVALUATION.md) separately. Do not provide
these fixtures to a model. Keep live operation disabled without new authority.

Use a private PowerShell terminal at the root of a trusted checkout. Review the
[verification record](../evaluation/VERIFICATION_NOTES.md) separately. Keep both files,
evaluation code and expected results out of retrieval, model inputs and candidate mounts.
Use synthetic data only. A working local installation needs no provider credential
for the foundation, memory and controlled verification steps.

## 1. Prepare an independent installation

Prerequisites are Git, Python 3.12, uv 0.10.12, Docker with Linux containers,
Compose v2 or later, local directory sharing, free loopback ports 5432, 8000,
8100 and 55432–55434, and network access for locked dependencies, images
and the first pinned embedding download. On Windows start Docker Desktop
with WSL 2. Use a private development machine. Run one setup at a time.

Set `$source` to the path of your trusted repository, reviewed bundle or approved clone URL. Run these commands from its parent directory. Skip the first two commands if you already opened a clean clone.
Never copy secrets, real data or artifacts. A separate clone must never be
used to evade the shared provider ledger. Keep live work on the authorized
operator host with its existing ledger.

```powershell
git clone --no-hardlinks "$source" ResolveOS-demo
Set-Location ResolveOS-demo
docker version
docker info --format '{{.OSType}}'
docker compose version
uv sync --locked --group semantic
if (!(Test-Path .env)) { uv run --locked python scripts/dev_env.py }
if (!(Test-Path .env.crm)) { uv run --locked python scripts/crm_env.py }
uv run --locked --group semantic python -m resolveos.memory prepare
$crm = @('--env-file','.env.crm','-f','compose.crm.yaml')
docker compose --profile test --profile tools config --quiet
docker compose @crm --profile test --profile tools --profile build config --quiet
docker compose up -d --wait db test-db
docker compose @crm up -d --wait crm-db crm-test-db
docker compose build api
docker compose @crm build crm runner evaluator
docker compose run --rm migrate
docker compose run --rm migrate alembic check
docker compose @crm run --rm crm-admin migrate
docker compose @crm run --rm crm-admin seed
docker compose @crm up -d --wait crm
uv run --locked python -m sample_crm.diagnose policies
docker compose up -d --wait api
Invoke-RestMethod http://127.0.0.1:8000/health/live
Invoke-RestMethod http://127.0.0.1:8000/health/ready
```

Stop at any failed command. Expect Linux, healthy processes and no outstanding
schema changes. The migration container uses owner privileges. The application
uses the restricted login. For a native API stop the Compose API and run
`uv run --locked --group semantic resolveos serve` in another terminal.
Keep Docker authority on the trusted worker. The default API image has no
Docker socket or provider key. Never run modified candidate Python on the host.

## 2. Create a team and issue

Run bootstrap once with a new slug and email. Enter a unique password at the hidden prompts.

```powershell
docker compose run --rm migrate resolveos bootstrap --name "Demo Team" --slug demo-team --email demo-admin@example.org --full-name "Demo Admin"
```

In [local Swagger](http://127.0.0.1:8000/docs), POST to
`/api/v1/auth/login` with the email and password. Authorize with the returned access token.
GET `/api/v1/auth/me` for the user id and the organization in memberships.
POST to `/api/v1/organizations/{organization_id}/issues` with a new
`problem_statement` in JSON. Use an original synthetic problem in the approved scope.
Record the issue id. Inspect the issue, messages and authorized audit events.
Do not put tokens in commands, reports or shared output.

```powershell
$org = Read-Host 'Organization UUID'
$actor = Read-Host 'Authorized administrator or engineer UUID'
$issue = Read-Host 'Issue UUID'
$scope = @('--org',$org,'--actor',$actor,'--issue',$issue)
$memory = @('run','--locked','--group','semantic','python','-m','resolveos.memory')
$agent = @('run','--locked','--group','semantic','python','-m','resolveos.agent')
uv @memory init @scope
uv @memory ingest @scope --name operations.md
uv @memory index @scope
uv @memory inspect @scope
uv @memory history @scope
uv @memory search @scope --tier archive 'reporting period'
uv @memory search @scope --tier recall --mode exact $issue
```

Use a visible evidence id from memory or the parent document id of a
retrieval hit to inspect the source as an authorized reader.

```powershell
$proof = Read-Host 'Evidence UUID from the record'
uv @memory evidence @scope --ref $proof
$document = Read-Host 'Parent document UUID from the archive hit'
uv @memory original @scope --ref $document
```

Only ingest approved business documents. Read the original message and policy
version, applicability dates and actor before treating a hit as support.
The operator CLI assumes a trusted identity. Use authenticated HTTP for shared access.

## 3. Optional live access

**The audit campaign has no requests left.** Stop here for live operations unless
the operator has separately authorized the plan, scope, campaign name, limits and
a replacement key. Confirm the organization is still Free. Revoke any key shared
in chat. Set GROQ_API_KEY privately in the ignored .env or through a secret manager.
Never put secrets in a template. Use the authorized installation and its existing
.resolve_cache/groq.sqlite3. Do not reset quotas, change ledgers or enable paid fallback.

```powershell
$campaign = Read-Host 'Authorized campaign name'
$calls = [int](../Read-Host 'Authorized total requests including screening and retries')
$tokens = [int](../Read-Host 'Authorized total reserved tokens')
$env:RESOLVEOS_LLM_PROVIDER = 'groq_free'
$env:RESOLVEOS_LLM_MODEL = 'groq-multi-v1'
$env:RESOLVEOS_LLM_ORGANIZATION = $org
$env:RESOLVEOS_LLM_CRM_ORGANIZATION = $org
$env:RESOLVEOS_LLM_LIVE_EVAL_ENABLED = 'true'
$env:RESOLVEOS_LLM_CONFIRM_FREE_PLAN = 'true'
$env:RESOLVEOS_LLM_SYNTHETIC_ONLY = 'true'
$options = @{
    campaign=$campaign
    campaign_calls=$calls
    campaign_tokens=$tokens
    calls=16
    tools=14
    retries=1
    scans=64
    assessments=8
    seconds=600
    cache_seconds=600
    timeout=22
}
$env:RESOLVEOS_LLM_TIMEOUT_SECONDS = '90'
$env:RESOLVEOS_LLM_MAX_OUTPUT_TOKENS = '900'
$env:RESOLVEOS_LLM_CONTEXT_WINDOW = '32000'
$env:RESOLVEOS_LLM_OPTIONS = $options | ConvertTo-Json -Compress
uv @agent provider-check
```

Provider-check is local. Require configured and live to be true. Consult
[the operating limits](../engineering/REPAIR_WORKFLOW.md) for approved per-run limits.
Use these per-run settings only within the authorized campaign. They match
the single-repair driver. Campaign ceilings and model limits still take
precedence. The generic settings are insufficient for engineering.
All live alternatives below share the one total. Choose only approved operations.
A validation error, deadline or exhausted allowance can end an investigation early.

## 4. Start and inspect a real investigation

Before live engineering, perform this offline capacity check. Use the
same working directory, campaign and existing ledger throughout. The
standalone check uses the evaluation driver's profile. An application
using custom allocations also checks its own settings at start.

```powershell
uv run --locked --group semantic python -m evaluation_fixtures.agent.live --preflight --campaign $campaign --calls $calls --tokens $tokens
if ($LASTEXITCODE) { throw 'Insufficient repair capacity. Stop without starting a live run.' }
```

The [minimum envelope](../intelligence/MULTI_MODEL.md) is 66 slots and 120,576 units.
Capacity available is a local estimate, never authorization. For an
exhausted campaign stop until separate authorization and adequate daily
capacity both exist. For a minute limit recheck only after the indicated
delay. Never switch ledgers to make the check pass.

Use `uv @agent run @scope` for investigation alone. For an engineering session
start on a fresh issue with no active run. Verify the local export against a
separately approved revision. The audited digest is specific to this synthetic export.

```powershell
$approved = 'e199e81db827cf144b51fbb6261a737031e5119721fc3f7976f9566a037f6fdc'
$actual = uv run --locked python -c "from resolveos.sandbox.workspace import digest,snapshot; print(digest(snapshot()))"
if ($actual -ne $approved) { throw 'Export drift requires a new review' }
$env:RESOLVEOS_ENGINEERING_ORG = $org
$env:RESOLVEOS_ENGINEERING_BASELINE = $approved
uv @agent engineer @scope
```

At the prompt supply a JSON objective with profile, scope, expected and
observed fields from the report and approved business material. Choose
coverage as described in [the workflow](../engineering/REPAIR_WORKFLOW.md).
Use investigate_only for unsupported coverage. Never supply hidden checks,
reference patches, expected diagnoses or model responses. A publication
destination must already be configured before a remotely eligible run.

```powershell
uv @agent latest @scope
$run = Read-Host 'Run UUID'
uv @agent inspect @scope $run
uv @agent events @scope $run
```

For WAITING_FOR_INPUT read the actual question, then use the interrupt id.

```powershell
$interrupt = Read-Host 'Current clarification interrupt UUID'
uv @agent respond @scope $run $interrupt
uv @agent resume @scope $run
```

Enter an Answer JSON object containing choice ANSWER or PARTIAL and an honest
response string. Resume only after a valid answer. Inspect the journal and
memory again. For engineering evidence use the following commands as an authorized reviewer.

```powershell
uv @agent engineering @scope $run
uv @agent attempts @scope $run
uv @agent verification @scope $run
$attempt = Read-Host 'Existing candidate attempt UUID'
uv @agent diff @scope $run $attempt
uv @agent preview @scope $run
```

If there is no attempt, record the blocker and do not request a diff or approval.
The worker executes verification when the registered action is accepted. Inspect
baseline, candidate and receipt digests, outcomes, remaining failures and regressions.
Infrastructure failure gives no behavioral verdict. Cancel an eligible run with
`uv @agent cancel @scope $run`. Investigate unknown outcomes before starting more work.

## 5. Reproduce controlled verification and recovery

These independent commands require disposable test databases. The final three
also need Docker and the trusted images. Run from a clean terminal without
live provider configuration. The final drill kills its own worker processes.

```powershell
uv lock --check
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy --strict src/resolveos sample_crm/collection_crm sample_crm/diagnose.py
uv run --locked --group semantic pytest -q -ra
uv run --locked --group semantic python -m evaluation_fixtures.memory.runner
uv run --locked --group semantic python -m evaluation_fixtures.agent.retrieval
uv run --locked --group semantic python -m evaluation_fixtures.agent.runner
uv run --locked --group semantic python -m evaluation_fixtures.engineering.runner
uv run --locked --group semantic python -m evaluation_fixtures.crm.evaluate
uv run --locked --group semantic python -m evaluation_fixtures.engineering.runner --docker
uv run --locked --group semantic python -m evaluation_fixtures.engineering.restart --docker
```

The engineering Docker runner includes a controlled failed attempt and revised
attempt. Compare the two candidate identities, the actual failing receipt, reflection,
new hypothesis and review state. Proposals are fixtures. The controller and
protected checks execute for real. The restart drill prints a local preview and
deletes its temporary artifacts. Neither program approves or publishes anything.

On Windows a preexisting shared pytest temp directory may deny access.
Run the following in a new PowerShell session at the repository root before
retrying the relevant test command. Keep the new directory private.

```powershell
$tmp = Join-Path ([IO.Path]::GetTempPath()) ('resolveos-test-' + [guid]::NewGuid().ToString('N'))
$env:TEMP = (New-Item -ItemType Directory -Path $tmp -ErrorAction Stop).FullName
$env:TMP = $env:TEMP
uv run --locked --group semantic pytest -q -ra -o "cache_dir=$tmp\cache"
```

## 6. Optional gated live evaluation

Only after section 3 and export approval, choose an authorized command.
These use disposable synthetic data and cannot publish. Run one repair first,
then check remaining allowance before each additional case. Do not loop on failures.

```powershell
$live = @('run','--locked','--group','semantic','python','-m','evaluation_fixtures.agent.live','--live','--confirm-free-plan','--campaign',$campaign,'--calls',"$calls",'--tokens',"$tokens")
uv @live --repair dashboard
```

Inspect the actual outcome, screening counters, model mix, candidate
origin, receipt and independent review first. If present, keep the
local_preview private for human review. A missing candidate has no
repair score. The following are separate alternatives after the primary
attempt ends and only with enough explicitly approved capacity.

```powershell
uv @live --repair boundary
# Only one authorized case at a time. Stop at an unresolved decision or capacity gate.
uv @live --cases policy
# Separate product enrollment starts the full discovery graph and can reach human gates.
# uv @live --cases productivity
uv @live --probes benign hostile safety risk clarification
```

The separate clarification probe is a no-tool intake check. The optional
--secondary-reasoning investigation mode selects compatible Qwen routes.
It cannot replace the primary patch author or authorize self-review.

## 7. Human review and external delivery

Default mode is preview. The audit has no authorized publication target.
For a future authorized run, first configure a dedicated approved export
and exact base commit per [GitHub integration](../operations/GITHUB_INTEGRATION.md).
Provide the scoped token only to the publication operator. Review the exact
patch, evidence, model review, risks, destination and outgoing title and body.
Do not upgrade a preview approval or approve an unsupported candidate.

For a genuine pending PATCH interrupt the authorized reviewer runs
`uv @agent respond @scope $run $interrupt` with the current **patch** interrupt
id. Enter an Answer object with the exact binding, a response and a human
choice of APPROVE, DENY, TESTS, CHANGES or REINVESTIGATE. Changes require
new verification and review. Only an explicitly authorized publisher with a
matching remote approval may execute these two commands.

```powershell
uv @agent publish @scope $run
uv @agent pr-status @scope $run
```

Open the returned URL only after confirming repository, base, head and draft state.
Inspect review feedback and checks. An unknown outcome requires read-only
reconciliation and possibly manual inspection. Never merge or deploy from this workflow.

When finished, close the private terminal and stop only your own demo projects
with `docker compose --profile test down` and
`docker compose @crm --profile test down`. Keep persistent volumes private.
