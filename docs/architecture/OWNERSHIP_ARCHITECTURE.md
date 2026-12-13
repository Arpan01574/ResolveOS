# ResolveFlow architecture

[Documentation](../README.md) · [Architecture](../README.md#architecture)

An enrolled issue retains a responsible person and a durable next check across
graph threads, API requests and engineering handoffs. This is part of the existing
Python application. A native process runs the queue. No provider is required for
tracking, dependency checks, reminders or the validation gates.

```mermaid
flowchart LR
  User[Authenticated member] --> API[FastAPI and ResolveGuard]
  Ops[Trusted operator] --> Flow[Flow commands and views]
  API --> Flow
  Flow -->|lock visible issue| DB[(PostgreSQL)]
  Product[ResolveProduct revisions and tickets] -->|release| DB
  Core[ResolveCore graph] -->|interrupt or response| DB
  DB -->|claim and renew| Worker[Native ResolveFlow worker]
  Worker -->|fenced segment| Core
  Worker -->|derive needs| Flow
  Worker -->|GET approved pull| GitHub[GitHub]
  Engine[ResolveEngine protected receipts] --> Gate[Delivery and acceptance gates]
  Product --> Gate
  Flow --> Gate
  Gate -->|request confirmation| DB
  Gate -->|admin closure| Memory[ResolveMemory candidate]
  Memory -->|private review or dispute| DB
  DB -->|scoped inbox and progress| API
```

## Transaction boundaries

An API request derives organization and user from authentication. The same
Store used by memory rechecks active membership and issue visibility. Issue
commands lock that issue before loading mutable state. The operator CLI has
direct database authority and must stay inside the trusted boundary. The only
new registered model operation, `flow_status`, reads the public projection in
the existing tool scope when delegated the flow capability. No model tool can submit a lifecycle command.

Enrollment is explicit by default. A configured organization can also opt into
unassigned intake. This creates a blocker and contacts an active administrator
when available. Assignment requires an active engineer or administrator.
Operational tracking uses the stored owner, or an active tenant administrator
for unassigned work or failure notices. Delegated reasoning always reloads
the original run actor. Service effects carry a job reference. They never
supply a review vote or human completion.

The issue message version, memory journal version and lifecycle sequence are
independent. A scoped lifecycle event can project status and updated time
through a narrowly granted trigger. A status change, progress read, claim,
heartbeat or reminder cannot advance a conversation, invalidate a pending
review by advancing memory, or change the approved plan. Answering a question,
revising requirements and recording a reviewed lesson use existing domain
writes. A changed revision, stale evidence or revoked authority can block
progress even after successful earlier work.

## Storage at Alembic 0006

Each new row has organization, issue, actor, identity and creation time.
Composite keys constrain references and membership. Actor activity, roles,
business transitions and evidence checks are application invariants. The
database role is trusted infrastructure. Never issue it to a client.

| Tables | Write model and relationships |
| --- | --- |
| flow_cases | One per enrolled issue. Owner, sequence and resolution cycle can change. |
| flow_events | Append-only ordered changes, before and after, message version, reason, optional job and typed service details. Includes ticket updates, observations, attestations and closure. |
| flow_tickets | One projection per immutable engineering ticket. State, owner and optimistic version can change. Plan edges stay in ResolveProduct. |
| flow_blockers | One open condition per issue and key. Only resolution fields change. A changed recipient or condition retains its predecessor. |
| flow_jobs | Scheduled typed references to a run, interrupt or blocker. Execution state, due time, lease and generation can change. Logical keys are unique per issue. |
| flow_attempts | Append-only claim, abandonment, retry, cancellation and result boundaries per job and generation. |
| flow_notices | Unique recipient, issue and event key. Only read time changes. |
| flow_targets | Immutable numbered problem contracts with original report, optional exact revision, plan or verification and criteria. |
| flow_deliveries | One immutable environment, artifact, proof event and digest per target. |
| flow_validations and flow_responses | One immutable assessment per delivery and one bound human response per successful request. Corrections require a fresh target. |
| flow_links | Immutable typed relationships within one organization. One canonical duplicate edge per issue. |

Migration grants the runtime role SELECT and INSERT on the new tables and
only the listed update columns on projections. It grants no delete or direct
issue status update. The projection trigger runs with a fixed search path,
checks the old status and issue version and updates the scoped row. Downgrade
refuses to discard ownership state. Back up first. Existing issues stay NEW
until their lifecycle is advanced.

## Handoffs and trust

ResolveProduct retains its mandate, approval and explicit release steps.
Reconciliation reads actual interrupts, active authority, the latest revision,
ticket dependencies and work reports. Manual blockers are independent. The
scheduler creates template notices and rechecks conditions before reminders.
Progress exposes status milestones without internal comments, paths, drafts,
prompts, raw checks or evaluator data. Read state belongs to the recipient.

ResolveEngine remains the authority for protected candidate evidence. No
queue job executes candidate code, controls Docker, publishes a branch or
merges a PR. Remote summaries retain observed facts separately. Even a merge
needs delivery evidence, checks and a bound human response.

On closure ResolveMemory captures an event reference and an issue-private
candidate. The learning event links prior attempts and hypotheses. Reviewed
promotion uses existing archival ingestion, with no organization-wide copy.
Reopening disputes the candidate and removes its linked document from default
current retrieval. The historical source remains available to authorized
reviewers. Similarity is a lead for investigation.

See [lifecycle](../product/ISSUE_LIFECYCLE.md), [operations](../operations/WORKER_OPERATIONS.md),
[measurements](../evaluation/OWNERSHIP_EVALUATION.md) and [integration results](../FINAL_EVALUATION.md).
