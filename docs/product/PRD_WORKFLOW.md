# Product operator workflow

[Documentation](../README.md) · [Workflows](REQUIREMENTS.md)

**Intake and evidence.** The server rechecks the accepted classification and product destination before handing over. Attribute statements to the current stakeholder and preserve conflicting positions through revision review. See the [product and ownership results](../FINAL_EVALUATION.md#product-and-ownership) for controlled examples.

Use PowerShell from the repository root. See [setup and issue creation](../guides/DEMO_RUNBOOK.md).
The stock API has no provider key. The product runner is the reproducible offline
path. It uses disposable databases, synthetic actors, registered tools, the real
CollectCRM service and PostgreSQL checkpoints. It does not require any cloud account.

```powershell
uv sync --locked --group semantic
uv lock --check
# Prepare private configuration only in a new trusted checkout with blank templates.
if (!(Test-Path .env)) { uv run --locked python scripts/dev_env.py }
if (!(Test-Path .env.crm)) { uv run --locked python scripts/crm_env.py }
$crm = @('--env-file','.env.crm','-f','compose.crm.yaml')
docker compose build api
docker compose up -d --wait db test-db
docker compose run --rm migrate
docker compose run --rm migrate alembic check
docker compose up -d --wait api
docker compose @crm up -d --wait crm-test-db
uv run --locked --group semantic python -m evaluation_fixtures.product.runner
uv run --locked --group semantic pytest -q -ra
```

Use only a disposable test server at the prescribed test ports. Avoid existing
service port conflicts. Never reset a shared database. The normal profile needs
the pinned local semantic model prepared as described in the runbook. Existing
ignored configuration was used during local verification. The missing working-tree
.env.example was left untouched. A fresh checkout includes its tracked template.

## Authorized application use

The following is an operator reference. Production entry points require a
configured, scoped provider and an authorized campaign. Follow the
[synthetic CRM setup](../guides/DEMO_RUNBOOK.md) for approved read-only access.
The trusted operator environment must point to the same migrated database and
configured CRM organization as the application. Do not give end users CLI access.

```powershell
$org = Read-Host 'Organization UUID'
$issue = Read-Host 'Existing issue UUID'
$actor = Read-Host 'Engineer UUID'
$admin = Read-Host 'Administrator UUID'
$reviewer = Read-Host 'Appointed stakeholder or admin UUID'
$scope = @('--org',$org,'--actor',$actor,'--issue',$issue)
$governor = @('--org',$org,'--actor',$admin,'--issue',$issue)
$human = @('--org',$org,'--actor',$reviewer,'--issue',$issue)
uv run --locked python -m resolveos.agent product @scope
$run = Read-Host 'Run UUID'
uv run --locked python -m resolveos.agent inspect @scope $run
uv run --locked python -m resolveos.agent events @scope $run
uv run --locked python -m resolveos.agent product-assign @governor --reviewer $reviewer
```

Appoint a reviewer after investigation creation. Revoke with
`product-assign @governor --revoke`. If the first draft predates assignment,
request a refreshed revision before review. Start another product run on the same
issue if the original run is terminal. The existing investigation and history persist.

The graph may consult the original report, past replies, duplicates, activity
breakdown, current business documentation and approved source snapshot. It can
clarify the business objective, users or constraints and compare options as needed.
An existing capability can lead to an explanation with no PRD or tickets.

```powershell
$interrupt = Read-Host 'Pending clarification UUID'
uv run --locked python -m resolveos.agent respond @human $run $interrupt
uv run --locked python -m resolveos.agent resume @scope $run
uv run --locked python -m resolveos.agent product-view @scope status
uv run --locked python -m resolveos.agent product-view @scope history
uv run --locked python -m resolveos.agent product-view @scope document --number 1
uv run --locked python -m resolveos.agent product-view @scope markdown --number 1
uv run --locked python -m resolveos.agent product-view @scope requirement --number 1 --key report
uv run --locked python -m resolveos.agent product-view @scope compare --base 1 --number 2
uv run --locked python -m resolveos.agent product-view @scope conflicts
$source = Read-Host 'Cited message or action UUID'
uv run --locked python -m resolveos.agent product-view @scope source --source $source
```

Respond prompts accept one JSON line, for example
`{"choice":"PARTIAL","response":"Only team leads are affected."}`.
Use ANSWER for a complete reply. Select real IDs and revision numbers from your
own results. The example keys and numbers illustrate the evaluation workflow.

## Conflict and approval decisions

An engineer or admin checks every field and statement before disclosing an exact
revision to an assigned stakeholder. Skip disclosure for an appointed admin.
For a conflict, select an existing position and supply a complete replacement
Requirement matching the chosen source. The server creates a new revision.
Review the new digest and, for a stakeholder, disclose that revision separately.

```powershell
uv run --locked python -m resolveos.agent product-disclose @scope
uv run --locked python -m resolveos.agent product-view @human conflicts
uv run --locked python -m resolveos.agent product-resolve @human
uv run --locked python -m resolveos.agent product-view @scope status
uv run --locked python -m resolveos.agent product-view @human approvals
$reviewRun = Read-Host 'Run UUID in the current review'
$review = Read-Host 'Pending PRD interrupt UUID'
uv run --locked python -m resolveos.agent respond @human $reviewRun $review
uv run --locked python -m resolveos.agent resume @scope $reviewRun
```

* Disclosure and optional archive take `{"number":2,"digest":"<revision SHA-256>"}`.
* A resolution takes `{"expected":1,"conflict":"<pair UUID>","selected":"<position UUID>","reason":"Keep assignment scope","replacement":<full Requirement object>}`.
  Copy and amend the relevant requirement from the document. Remove the losing
  source, retain the selected message UUID and check the access and criteria.
* A PRD decision takes `{"choice":"APPROVE","binding":"<interrupt binding>","response":"Approved for the specified pilot."}`.
  Use the binding from approvals, distinct from the document digest.
  REJECT, REQUEST_INFORMATION and REQUEST_CHANGES preserve the reason.
  The model must propose a new version before a changed PRD can be approved.

## Engineering intake

```powershell
uv run --locked python -m resolveos.agent product-view @scope plans
uv run --locked python -m resolveos.agent product-release @scope
uv run --locked python -m resolveos.agent product-view @scope tickets
uv run --locked python -m resolveos.agent product-view @scope trace
uv run --locked python -m resolveos.agent product-view @scope handoff
uv run --locked python -m resolveos.agent product-archive @governor
```

Review scope, verification, coverage and dependencies before release. Supply
`{"number":2,"digest":"<revision SHA-256>","plan":"<plan SHA-256>","reconcile":[]}`.
For a later batch explicitly list the previous ticket UUIDs from plans after reviewing
impact. An admin may optionally archive approved sections. No issue closes here.

## API and recovery

Use a bearer token under `/api/v1/organizations/{org}/issues/{issue}`.
POST `/product/runs` starts discovery. GET `/product?view=progress` is the
business timeline. GET `/product?view=compare&base=1&number=2` illustrates the
same view names and parameters as the CLI. GET `/product?view=ticket&ticket={uuid}`
reads a ticket by ID. POST `/product/authority` takes a reviewer UUID or null.
POST `/product/disclose`, `/product/resolve` and `/product/tickets` take the payloads
above. Respond through POST `/agent/runs/{run}/interrupts/{interrupt}/respond`.
A RECORDED acknowledgment leaves the run owner responsible for resuming.

After a restart inspect the run, head and pending interrupt before retrying.
Resume a runnable graph on its existing thread. Replay the same release to
recover issued IDs. If a review is stale, cancel the waiting run with
`uv run --locked python -m resolveos.agent cancel @scope $run`, then start a new
product run to reconcile updated input. Check issue and campaign budgets first.
Uncertain provider outcomes require manual review. See [governance](PRODUCT_GOVERNANCE.md).
