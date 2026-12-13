# Running a repair investigation

[Documentation](../README.md) · [Development](DEVELOPMENT.md)

**Verification scope.** Start from a committed, supported disposition and a matching specialist handoff. Inspect the revalidated report filters, expected settled result, observed dashboard total and approved profile. The trusted runner records the scoped business measurement before teardown. Compare both amount and count. Keep verification, independent patch review, human approval, trusted delivery and requester validation separate. [Protected verification results](../FINAL_EVALUATION.md#engineering-and-recovery)

For the disposable live path use the [authorized commands](../guides/DEMO_RUNBOOK.md).
The driver pins the export and disables external publication. It supplies
an ordinary report and approved scope. The model must select its own
actions and produce any edits. If no candidate is generated, record the
actual exit and preserve the ledger. Compare the [live investigation](../FINAL_EVALUATION.md#accepted-dashboard-decision)
with the protected recovery command, which uses supplied fixtures.
A [linked continuation](../intelligence/LLM_CONFIGURATION.md#linked-investigation-recovery-and-independent-checks)
requires the original owner, evidence, profile and separately authorized operator scope.

Use a trusted operator terminal in the Git root. The actor argument identifies the existing operator on a trusted host. Never give business users shell access. Multi-user callers use authenticated HTTP instead. All work here is for approved synthetic data.

## Prepare the development environment

Use Python 3.12 and uv. Skip environment generation for existing files. Start the databases, migrate with the owner, then use the restricted application role. The following PowerShell example assumes a dedicated local development installation with Docker available.

```powershell
uv sync --locked --group semantic
if (!(Test-Path .env)) { uv run --locked python scripts/dev_env.py }
if (!(Test-Path .env.crm)) { uv run --locked python scripts/crm_env.py }
docker compose config --quiet
docker compose --env-file .env.crm -f compose.crm.yaml config --quiet
docker compose up -d --wait db
docker compose build api
docker compose run --rm migrate
docker compose up -d --wait api
docker compose --env-file .env.crm -f compose.crm.yaml up -d --wait crm-db
docker compose --env-file .env.crm -f compose.crm.yaml build crm runner evaluator
docker compose --env-file .env.crm -f compose.crm.yaml run --rm crm-admin migrate
docker compose --env-file .env.crm -f compose.crm.yaml run --rm crm-admin seed
docker compose --env-file .env.crm -f compose.crm.yaml up -d --wait crm
```

For native PostgreSQL, use the migration owner URL only for these commands. Restore the application URL afterwards. The CRM database must be separate. See [development](DEVELOPMENT.md) and [CRM setup](CRM.md).

```powershell
uv run --locked alembic upgrade head
uv run --locked alembic check
```

The API image does not need a Docker socket or repository mount. Run the engineering worker from a trusted native checkout with the approved Docker CLI and durable artifact directory. Do not mount host credentials or the socket into candidate containers. A native API process needs the same enrollment to drive engineering operations. Never use a production database.

## Register the approved export

Create an organization, an engineer or administrator and an issue using the [existing setup](../../README.md). Substitute their real UUIDs. Check the current digest against an independently reviewed revision. Do not automatically adopt changed source.

```powershell
$org = 'ORGANIZATION_UUID'
$actor = 'ENGINEER_UUID'
$issue = 'ISSUE_UUID'
$scope = @('--org',$org,'--actor',$actor,'--issue',$issue)
uv run --locked python -c "from resolveos.sandbox.workspace import digest,snapshot; print(digest(snapshot()))"
$env:RESOLVEOS_ENGINEERING_ORG = $org
$env:RESOLVEOS_ENGINEERING_BASELINE = 'e199e81db827cf144b51fbb6261a737031e5119721fc3f7976f9566a037f6fdc'
uv run --locked python -m resolveos.memory ingest @scope --name operations.md
```

These enrollment and GitHub variables are process environment settings. Load only reviewed business documents. Do not ingest hidden checks or patch examples.

## Authorize a live synthetic run

Each campaign has its own limits. Keep the existing ledger, avoid exposed credentials and require explicit authority for each new campaign. Use the organization-approved secret manager to inject GROQ_API_KEY. The following example requires explicit authorization for a separate campaign, its exact limits and the confirmed Free plan. Supply the authorized options as a JSON object in the process environment. Use the same campaign name and ledger for every request covered by one authorization.

```powershell
$env:RESOLVEOS_LLM_PROVIDER = 'groq_free'
$env:RESOLVEOS_LLM_MODEL = 'groq-multi-v1'
$env:RESOLVEOS_LLM_ORGANIZATION = $org
$env:RESOLVEOS_LLM_CRM_ORGANIZATION = $org
$env:RESOLVEOS_LLM_LIVE_EVAL_ENABLED = 'true'
$env:RESOLVEOS_LLM_CONFIRM_FREE_PLAN = 'true'
$env:RESOLVEOS_LLM_SYNTHETIC_ONLY = 'true'
$env:RESOLVEOS_LLM_OPTIONS = Read-Host 'Authorized repair settings JSON from the demonstration runbook'
uv run --locked python -m resolveos.agent provider-check
```

See [LLM configuration](../intelligence/LLM_CONFIGURATION.md) for option syntax. Configure only explicitly authorized values. The default eight decisions, eight tools, three assessments, 32 guard scans and 120 active seconds can stop a repair before review. The short fixture flow alone needs six decisions, an independent review and six safety assessments. Guard scans depend on content. Each controller invocation uses at most 90 seconds and the remaining active time less a cleanup margin. When explicitly allowed, use RESOLVEOS_LLM_TIMEOUT_SECONDS for the decision timeout and options.timeout for each provider request. Any excess decision timeout can accommodate rolling quota waits. Never extend a campaign to force a passing demonstration.

Run the [offline capacity check](../guides/DEMO_RUNBOOK.md) before starting. The
engineering preflight enforces the [task reservations](../intelligence/MULTI_MODEL.md)
and rejects the generic three-assessment configuration before inference.
Neither a preflight nor a provider check authorizes a campaign.

## Investigate and review

```powershell
uv run --locked python -m resolveos.agent engineer @scope
```

At the objective prompt, enter a reviewed scope, expected behavior and observed discrepancy. Select the profile independently of the model. A sample objective follows.

```json
{"profile":"collection_dashboard","scope":"the reporting window confirmed by the requester in Asia/Kolkata, all agents","expected":"Match the approved receipt total","observed":"Dashboard amount exceeds reconciled receipts"}
```

Use date_boundary for date semantics, candidate_verification for both groups and investigate_only when no profile covers a new problem. Source inspection, archive lookup, diagnostics and localization may occur in different orders. The model must cite an inspected symbol to record a cause. An edit proposal cites that action and includes the baseline, rationale, risk and patch.edits containing path, before and after. Replacements must be unique against the original. They must preserve protected files and pass bounded parsing. A clean workspace is used for every attempt.

```powershell
$run = 'RUN_UUID'
uv run --locked python -m resolveos.agent latest @scope
uv run --locked python -m resolveos.agent engineering @scope $run
uv run --locked python -m resolveos.agent events @scope $run
uv run --locked python -m resolveos.agent attempts @scope $run
$attempt = 'ATTEMPT_UUID'
uv run --locked python -m resolveos.agent diff @scope $run $attempt
uv run --locked python -m resolveos.agent verification @scope $run
uv run --locked python -m resolveos.agent preview @scope $run
$interrupt = 'INTERRUPT_UUID'
uv run --locked python -m resolveos.agent respond @scope $run $interrupt
```

For a patch response use a current authorized reviewer identity and the binding returned with the pending request. Inspect the exact diff, checks, review concerns, outgoing title, body and destination first. The following example declines publication.

```json
{"choice":"TESTS","response":"Check a second report interval","binding":"REPLACE_WITH_THE_64_CHARACTER_BINDING"}
```

Patch choices are APPROVE, DENY, CHANGES, TESTS and REINVESTIGATE. Feedback ends this run with a handoff. A changed patch or target requires a fresh verification and review. For ordinary clarification answer with ANSWER or PARTIAL and a response, then resume. Use the original operator's scope for resume.

```powershell
uv run --locked python -m resolveos.agent resume @scope $run
uv run --locked python -m resolveos.agent cancel @scope $run
```

Resume and cancel are alternatives for eligible runs. The checkpoint and action journal prevent blind replay. After a crash the reserved sandbox operation can recover its persisted receipt. A missing result yields UNKNOWN_OUTCOME. Inspect artifacts and use the [sandbox recovery procedure](../security/SANDBOX.md) before another investigation. Cancellation cannot recall an already dispatched process. It prevents adoption of its late result. Failed tests require a reflection tied to the failed action and a revised hypothesis. No more than three distinct attempts are allowed. Infrastructure failures and insufficient coverage require operator follow-up.

Publication is a separate CLI operation. Configure the [approved destination](../operations/GITHUB_INTEGRATION.md) before seeking human approval. Use the enrolled publisher's scope and only run these commands with explicit authorization for that exact remote.

```powershell
uv run --locked python -m resolveos.agent publish @scope $run
uv run --locked python -m resolveos.agent pr-status @scope $run
```

## Application interface

Use bearer authentication under /api/v1/organizations/{organization_id}/issues/{issue_id}/agent/runs. POST /engineering with the objective starts a synchronous graph segment. GET /{run_id}/engineering includes localization, hypotheses, attempts, receipts, blockers, approval preview and publication metadata for engineers and administrators. Authorized business users see only run ID, progress status and closure flag. GET /{run_id}/engineering/attempts/{attempt_id} returns the restricted diff, proposal and receipt. Use existing /resume, /cancel and /interrupts/{interrupt_id}/respond operations. Neither an approval nor a merged PR closes the issue.
