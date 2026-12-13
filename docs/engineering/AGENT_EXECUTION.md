# Operating ResolveCore

[Documentation](../README.md) · [Development](DEVELOPMENT.md)

**Decision boundaries.** A scoped read can request evidence without deciding the issue. Each classification has one claim. Opposing roles for the same citation stop before metered review, with at most one authorized correction on the same run. Scoped independent review requires an explicit boolean for every cited observation. Any negative, unknown or missing key blocks commitment. Safety, owner, version and specialist checks still apply. [Decision and handoff](../FINAL_EVALUATION.md#accepted-dashboard-decision)

For product discovery use the [PRD workflow](../product/PRD_WORKFLOW.md). Product
responses from a separate reviewer return RECORDED. Enrolled issues can queue a bound
resume for the original owner. See [worker policy](../operations/WORKER_OPERATIONS.md).
Unenrolled flows retain explicit resumption. Product runs require their own campaign
authorization and cannot consume a repair allocation without permission.

For code changes, use the [engineering workflow](REPAIR_WORKFLOW.md). The
engineer command adds a scoped objective. The ordinary run command
does not delegate edits. Inspect events for SANDBOX_RESERVED before
recovering an interrupted execution. Resume never blindly reissues a
reserved candidate invocation. Engineering records include receipt and
workspace references for reconciliation.

## Native and development setup

Use Python 3.12 from the Git root. Keep the database and CRM credentials separate. The [project setup](../../README.md) and [CRM guide](CRM.md) cover provisioning. For a fresh local setup with Docker available for the databases, run the following. Skip any environment generator when its file exists.

```powershell
uv sync --locked --group semantic
if (!(Test-Path .env)) { uv run --locked python scripts/dev_env.py }
if (!(Test-Path .env.crm)) { uv run --locked python scripts/crm_env.py }
docker compose up -d --wait db
docker compose run --rm migrate
docker compose --env-file .env.crm -f compose.crm.yaml up -d --wait crm-db
uv run --locked python -m sample_crm.collection_crm migrate
uv run --locked python -m sample_crm.collection_crm seed
uv run --locked python -m sample_crm.collection_crm serve
```

With native databases, use an existing ResolveOS PostgreSQL installation with pgvector and a separate CollectCRM installation. Skip the Docker commands. Run the following against a designated development database with the migration owner's URL and then restore the restricted runtime URL. Use the CRM commands above in a separate terminal for the synthetic service. Never seed a shared or production database.

```powershell
uv run --locked alembic upgrade head
uv run --locked alembic check
```

The migration owner needs schema creation rights. Apply revisions 0001 through 0006. Revision 0006 refuses to discard ownership history. The product migration refuses to downgrade populated product history. The existing deployment names resolveos_owner and resolveos_app activate the grant branch. No runtime call runs PostgresSaver.setup. A schema change to the pinned saver requires a reviewed Alembic revision. Revision 0004 refuses downgrade with investigations. Revision 0003 downgrade drops the journal and checkpoints and refuses to discard committed classifications. Test downgrades only on disposable databases.

After configuring the [provider](../intelligence/LLM_CONFIGURATION.md), run the API locally in another terminal with the same authorized settings. The module command includes the checkout for optional CRM imports. Only run in a trusted checkout. The Compose API intentionally receives no provider credentials by default. CRM diagnostics rely on the host loopback address.

```powershell
uv run --locked --group semantic python -m resolveos.memory prepare
uv run --locked --group semantic python -m uvicorn resolveos.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

The ONNX preparation is optional for lexical and exact retrieval. For real investigations, provision the user and issue through the existing services. Use the UUIDs of that membership and issue. Ingest the reviewed handbook as admin once per demo organization. Run the CLI with a trusted operator identity. It reloads the chosen actor's access from the database.

```powershell
$org = Read-Host 'Organization UUID'
$issue = Read-Host 'Issue UUID'
$actor = Read-Host 'Actor UUID'
$scope = @('--org', $org, '--issue', $issue, '--actor', $actor)
uv run --locked python -m resolveos.memory init @scope
uv run --locked python -m resolveos.memory ingest @scope --name operations.md
uv run --locked --group semantic python -m resolveos.agent index @scope
uv run --locked --group semantic python -m resolveos.agent run @scope
uv run --locked python -m resolveos.agent latest @scope
$run = Read-Host 'Run UUID'
uv run --locked python -m resolveos.agent inspect $run @scope
uv run --locked python -m resolveos.agent events $run @scope --after 0
```

Use the next pair only for a pending interrupt. The CLI separates durable response submission from continuation. At the prompt enter a JSON object such as `{"choice":"ANSWER","response":"Include all agents in the selected reporting period."}`. Use PARTIAL for incomplete answers. For review use APPROVE or DENY and include the exact pending binding. A changed issue or memory revision invalidates review.

```powershell
$interrupt = Read-Host 'Pending interrupt UUID'
uv run --locked python -m resolveos.agent respond $run $interrupt @scope
uv run --locked --group semantic python -m resolveos.agent resume $run @scope
```

To stop an active investigation use `uv run --locked python -m resolveos.agent cancel $run @scope`. To reproduce local measurements see [the evaluation commands](../evaluation/AGENT_EVALUATION.md).

## Authenticated interface

Use a bearer token under `/api/v1/organizations/{organization_id}/issues/{issue_id}/agent/runs`. Operations use the current user. The client cannot supply a graph thread, checkpoint, capabilities, provider or privileged prompt.

| Method | Suffix | Effect |
|---|---|---|
| POST | empty | Create and synchronously run through a pause or stop |
| GET | empty | Recover the caller's latest run ID and state |
| GET | /{run_id} | State, budgets, objective, disposition, progress, pending prompt and available actions |
| GET | /{run_id}/events?after=0 | At most 50 ordered events after this sequence, repeat with the last sequence |
| POST | /{run_id}/interrupts/{interrupt_id}/respond | Validate and journal the answer, then resume if runnable |
| POST | /{run_id}/resume | Continue after process loss or a separately recorded response |
| POST | /{run_id}/cancel | Stop an active run as the initiator or an authorized admin |

A clarification answer becomes a visible issue message. Internal review comments remain private. Use the returned interrupt ID exactly once. Duplicate or unavailable interrupts and simultaneous workers return conflicts. The owner must retain the original authority. An admin can cancel an abandoned run without reading its private transcript. Poll for progress from another client during a segment. If a client disconnects, check latest before attempting another start.

## Journal, graph and recovery

```mermaid
flowchart LR
  Start --> Decide --> Execute
  Execute -->|continue| Advance --> Decide
  Execute -->|pending| Wait
  Wait -->|recorded response| Advance
  Execute -->|terminal| End
```

The durable schedule is a small [LangGraph checkpoint](https://docs.langchain.com/oss/python/langgraph/persistence) containing a step, route and pending identifier. A server-generated thread UUID belongs to exactly one scoped run. The graph uses synchronous persistence on a dedicated Psycopg session in a worker thread. Async domain calls return to the owning event loop. A PostgreSQL advisory lock serializes drivers. The partial unique active-run index serializes creation per issue. Issue row locks protect domain writes. Independent issues can proceed concurrently.

* agent_runs owns identity, delegation, objective, budget, projection, deadline, thread and last observed checkpoint. agent_actions uniquely orders attempts by run and step. agent_events holds the append-only sequence. agent_interrupts binds one question or review to an action and permits one pending interrupt per run.
* The graph never supplies authorization or business truth. Each decision commits a RESERVED action and budget before inference, releases the SQL transaction and records the validated proposal separately. A recovered reservation without a response becomes UNKNOWN_OUTCOME and escalates. It is never silently charged a second time.
* Execution checks issue and memory versions again. A savepoint groups the action's local changes, observations and evidence. A committed step is skipped on replay, including a crash before the next checkpoint. A rolled-back read may repeat. This does not guarantee exactly-once external effects. No external mutating operation is exposed.
* The pause node calls [interrupt](https://docs.langchain.com/oss/python/langgraph/interrupts) after the domain prompt is durable. Command resume signals that the backend already recorded a response. Restart also covers an answer committed before the graph saved its interrupt. Human waiting time is excluded. Lost connections, damaged checkpoints and storage errors may require manual intervention.
* Cancellation records a terminal state. In-flight remote work may finish or be billed. A late response cannot apply a new action. Tool transactions can briefly delay cancellation. A native worker must be started separately. Metered resume is disabled by default.

CREATED and RUNNING advance until WAITING_FOR_INPUT, WAITING_FOR_REVIEW, COMPLETED, HANDOFF_REQUIRED, ESCALATED, BUDGET_EXHAUSTED or CANCELLED. FAILED is reserved for terminal runtime failures. Storage and checkpoint errors can return a recoverable service error. Inspect and resume the existing run after restoring the service.

Default caps are 12 decisions including retries, 10 dispatched tools, 2 shared retries, 3 reflections, 120 active seconds, 480,000 estimated input tokens and 16,000 reserved output tokens. A configured live run also needs a positive USD cap. The issue limit is 100 total model reservations. One question pauses a turn. Two identical tool attempts at the same revision are the maximum. Three consecutive stalls escalate. The maximum retry count is configurable. No cycle resets these limits on restart.
