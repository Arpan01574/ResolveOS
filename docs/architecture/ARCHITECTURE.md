# Architecture

[Documentation](../README.md) · [Architecture](../README.md#architecture)

## Owner dispatch and delivery

The issue conversation reads an authenticated dispatch preview. The owner confirms a binding to current issue version, prior run, actor, cycle and server policy. ResolveCore creates the run under the issue lock and enqueues RESUME in the same transaction. ResolveFlow rechecks the lease and owner before executing, including the guard on every provider dispatch. A shared clarification grants only the original reporter’s bound reply. A qualifying handoff can produce a separately authorized specialist run. The trusted isolated deployment path rechecks backend approval, workspace and protected receipts before and after the ephemeral CRM service. [Operational gates](../guides/INSTALLATION.md#authorized-operation).

## Design decisions

| Question | Choice and trade-off |
|---|---|
| How should a worker resume after a quota wait? | Keep the reserved action and its input digest. A new action could send the same request twice. Both the [owner preview](../../src/resolveos/agent/intake.py) and the [worker](../../src/resolveos/agent/planner.py) enforce the [same start window](../../src/resolveos/agent/service.py). An expired job stays on record even if capacity has returned. |
| What if the worker missed its window? | A normal resume still fails. A separate [owner-confirmed recovery](../../src/resolveos/agent/unsent.py) can link a new investigation to one proven unsent action. It checks the campaign ledger, source version, scoped evidence and original decision history. When the original reservation has expired, closing it and creating the new run share a transaction. A denied or transmitted action is ineligible. |
| How should the agent handle an unknown answer? | Keep the answer and its scope. Suppress equivalent repeated questions while allowing follow-up on changed evidence. Treating an unknown as a fact would turn missing data into a classification. Free-text escalations can still repeat a question, as the [productivity case](../FINAL_EVALUATION.md#product-and-ownership) shows. |
| What can change when a requester clarifies a metric? | Bind a [narrow amendment](../../src/resolveos/product/amendment.py) to the saved revision and the new statement. Regenerating the whole document could change agreed requirements. A change outside the allowed fields needs separate review. |
| What proves a model-generated fix works? | Preserve the defective source and compare each candidate in an isolated workspace. Protected tests can reject a plausible patch. Independent review and human authorization still apply to the exact candidate. [Controlled results](../evaluation/ENGINEERING_EVALUATION.md) measure the evaluator separately from live model performance. |

## Integrated system and boundaries

The following views describe the local deployment. Arrows are calls or data dependencies. Deployment of a provider route or a publication adapter still requires separate authority. [How to follow a request](../guides/TECHNICAL_WALKTHROUGH.md) · [Measured evidence](../FINAL_EVALUATION.md)

### 1. System

```mermaid
flowchart LR
    Browser --> NiceGUI --> FastAPI
    CLI --> Services
    FastAPI --> Services[Scoped Python services]
    Services --> Core[ResolveCore and LangGraph]
    Core --> Memory[ResolveMemory]
    Core --> Product[ResolveProduct]
    Core --> Engine[ResolveEngine]
    Core --> Gateway[Model gateway]
    Core --> CRM[CollectCRM API and diagnostics]
    Engine --> Controller[Native Docker controller]
    Controller --> Linux[Isolated candidate and protected evaluator]
    Engine -. authorized only .-> GitHub
    Worker[ResolveFlow worker] --> Services
    Worker --> Core
    Services --> DB[(PostgreSQL and pgvector)]
    Memory --> DB
    Worker --> DB
    Product --> DB
    Engine --> DB
    CRM --> Separate[(CRM PostgreSQL)]
    Guard[ResolveGuard] --> FastAPI
    Guard --> Worker
    Bench[ResolveBench operator] --> CLI
    Bench --> Browser
```

### 2. Bounded investigation

```mermaid
flowchart TD
    Start[Authenticated objective] --> Context[Assemble scoped context]
    Context --> Budget{Authorized and within budget?}
    Budget -->|no| Stop[Block or escalate with reason]
    Budget -->|yes| Decision[Structured proposal]
    Decision --> Gate{Validate grant, arguments, references and state}
    Gate -->|reject| Retry{Retry available?}
    Retry -->|yes| Context
    Retry -->|no| Stop
    Gate -->|ask or review| Pause[Persist interrupt and checkpoint]
    Pause -->|bound answer and permitted resume| Context
    Gate -->|execute| Tool[Registered action]
    Tool --> Journal[Observation and spend journal]
    Journal --> Context
    Gate -->|terminal| EndState[Handoff or escalation]
```

### 3. Memory

```mermaid
flowchart LR
    Conversation[Issue facts and typed records] --> Core[Working context]
    Events[Messages and event evidence] --> Recall[Recall]
    Docs[Versioned sources and reviewed lessons] --> Archive[Archive]
    Recall --> Scope[Visibility and time filters]
    Archive --> Scope
    Scope --> Rank[Exact, text, cosine or rank fusion]
    Rank --> Core
    Core --> Pack[Keep mandatory facts and page excess]
    Pack --> Prompt[Bounded context with references]
    Pack --> Recall
    Reopen[Dispute] --> Archive
```

### 4. Five configured model roles

```mermaid
flowchart TD
    Req[Authorized synthetic request] --> Q[Ledger and route checks per dispatch]
    Q --> G[Llama Prompt Guard 2 86M for untrusted text]
    G -->|allowed| Route{Task}
    Route -->|routine| Small[GPT OSS 20B]
    Route -->|complex or patch| Large[GPT OSS 120B]
    Route -->|review or compatible secondary| Other[Qwen 3.8 27B]
    Route -->|risk assessment| Safety[GPT OSS Safeguard 20B]
    Small --> Validator[Typed validation and independent gates]
    Large --> Validator
    Safety --> Validator
    Other --> Validator
    G -->|rejected| Block[No tool dispatch]
```

These are logical roles. Multiple calls can occur for an action. Screening cache scope, quotas, role compatibility and independent review restrict reuse and fallback. A configured role does not imply a call. See [routing](../intelligence/MULTI_MODEL.md).

### 5. Engineering

```mermaid
flowchart LR
    Digest[Enrolled CRM digest] --> Reproduce[Protected baseline]
    Reproduce --> Find[Read, localize and support hypothesis]
    Find --> Edit[Structured candidate in new workspace]
    Edit --> Receipt[Controller and protected checks]
    Receipt -->|failed| Reflect[Retain attempt and reflect]
    Reflect -->|budget| Find
    Reflect -->|limit| Escalate
    Receipt -->|infrastructure failure| Block
    Receipt -->|recovered and preserved| Review[Independent review gate]
    Review --> Packet[Bound human decision and preview]
    Packet -. separately authorized .-> Draft[Draft publication]
```

### 6. Product

```mermaid
flowchart LR
    Ask[Business objective] --> Discovery[Sources, questions and alternatives]
    Discovery --> PRD[Immutable revision]
    PRD --> Check{Ready and consistent?}
    Check -->|no| Resolve[Clarify or resolve attributed positions]
    Resolve --> PRD
    Check -->|yes| Review[Disclosed exact revision]
    Review -->|changes| PRD
    Review -->|approve| Plan[Validate plan and dependency graph]
    Plan --> Release[Explicit release]
    Release --> Tickets[Scoped engineering tickets]
```

### 7. Durable worker

```mermaid
flowchart LR
    Due[Due jobs] --> Claim[Lock and claim with generation]
    Claim --> Lease[Heartbeat and lease]
    Lease --> Execute[Recheck scope and perform typed work]
    Execute --> Fence{Current generation?}
    Fence -->|yes| Commit[Commit outcome, event and next due job]
    Fence -->|no| Discard[Reject stale completion]
    Lease -->|expired| Recover[Reconcile or retry within policy]
    Recover --> Due
    Recover --> Dead[Unknown outcome or dead letter]
```

### 8. Lifecycle

```mermaid
flowchart LR
    Report --> Ownership[Assigned work]
    Ownership --> Wait[Input, approval or blocker]
    Wait --> Ownership
    Ownership --> Delivery[Delivery evidence]
    Delivery --> Validation[Acceptance checks]
    Validation -->|failed| Ownership
    Validation -->|passed| Reporter[Bound requester feedback]
    Reporter -->|unresolved| Ownership
    Reporter -->|confirmed| Close[Admin closure]
    Close -->|new evidence| Cycle[Reopen and dispute old lesson]
    Cycle --> Ownership
    Ownership --> Escalate
```

This view groups waits and excludes some terminal branches. See the [full state and authority table](../product/ISSUE_LIFECYCLE.md).

### 9. Trust boundaries

```mermaid
flowchart TB
    Untrusted[Browser, documents and model text] --> Validate[Session, scope and typed service boundary]
    Validate --> Store[Restricted application role]
    Validate --> Dispatch[Tool capability checks]
    Dispatch --> Host[Trusted controller]
    Host --> Candidate[Untrusted candidate container]
    Host --> Judge[Separate protected evaluator]
    Judge -->|observations| Host
    Host --> Proof[Receipt checked against digests]
    Proof --> Authority[Explicit human authorization]
    Operator[Native administration] --> Migration[Owner role and recovery]
    Operator --> Bench[Private evaluation objectives]
    Bench --> Judge
```

### 10. Data model

Selected logical relationships. Composite organisation and issue keys, uniqueness and runtime grants are detailed in the migrations. Dashed relationships describe logical associations across projections.

```mermaid
erDiagram
    organizations ||--o{ memberships : includes
    users ||--o{ memberships : holds
    organizations ||--o{ issues : scopes
    issues ||--o{ issue_messages : contains
    issues ||--o{ issue_events : audits
    issues ||--o{ agent_runs : investigates
    agent_runs ||--o{ agent_actions : journals
    agent_runs ||--o{ agent_interrupts : suspends
    issues ||--o{ memory_records : remembers
    knowledge_revisions ||--o{ knowledge_chunks : partitions
    agent_runs ||--o| engineering_investigations : starts
    engineering_investigations ||--o{ engineering_attempts : proposes
    engineering_attempts |o..o{ engineering_verifications : assesses
    issues ||--o{ product_revisions : versions
    product_revisions ||..o{ product_reviews : identifies
    product_plans ||..o{ engineering_tickets : releases
    issues ||--o| flow_cases : tracks
    flow_cases ||..o{ flow_jobs : schedules
    flow_jobs ||--o{ flow_attempts : records
    flow_cases ||..o{ flow_deliveries : receives
    flow_deliveries ||..o{ flow_validations : assesses
```

## Local interface

A separate loopback NiceGUI process owns display and process-local login sessions.
The authenticated API remains the authority for scopes, evidence, review decisions
and lifecycle writes. See [UI architecture](UI_ARCHITECTURE.md) and
[feature contracts](../evaluation/UI_COVERAGE.md). No database connection belongs in the UI.

## ResolveGuard deployment

The API performs bounded admission before parsing. A scoped admin projection
joins operational counts and optional configuration state without external
requests. A separate native CLI can inspect the engine, CRM and pinned files.
PostgreSQL advisory transaction locks serialize per-organization admissions.
Migration 0007 adds worker observations, independent of claim authority, and
guards the privileged lifecycle projection. The native maintenance path uses
the existing controller lock. Recovery is restricted to isolated verification.
See [operations](../operations/OPERATIONS.md) and [threat boundaries](../security/THREAT_MODEL.md).

[ResolveFlow](OWNERSHIP_ARCHITECTURE.md) extends the monolith at revision
0006. A separate native process claims typed PostgreSQL jobs for one tenant.
The issue is authoritative across runs. A closure requires a current
target, evidence, successful assessment, bound requester confirmation and
admin decision. See [state transitions](../product/ISSUE_LIFECYCLE.md).

[ResolveProduct](PRODUCT_ARCHITECTURE.md) adds a mutually exclusive product
profile, issue-scoped revisions, human decisions and engineering plans. It
uses the same transaction boundaries, graph, memory and model gateway. See
[the governance boundary](../product/PRODUCT_GOVERNANCE.md) before granting access.

## Integrated execution

The API, worker and operator CLI share authorization and PostgreSQL state.
Read permissions apply before ranking and again on direct evidence access.
The worker journals proposals, workspace and receipt identities. Reconciliation
uses those identities across process exits. The graph stores a private review
reference without changing the memory version covered by approval. The
Groq ledger is a separate persistent host resource. A database restore
alone cannot restore quota history. See the [recovery drill](../operations/BACKUP_AND_RECOVERY.md).

## API, identity and persistence

A single deployable Python API and an operator CLI share models and service
rules. PostgreSQL is the system of record. Alembic owns DDL. pgvector is
enabled in revision 0001 and used by ResolveMemory from revision 0002.

```mermaid
flowchart LR
  HTTP --> Middleware --> FastAPI
  FastAPI --> Identity --> RBAC
  RBAC --> Services
  Operator --> CLI --> Services
  Services --> SQLAlchemy --> PostgreSQL
  Alembic --> PostgreSQL
```

Dependencies establish a request transaction. Authentication reloads the user.
The organization path selects an active membership, then permissions and
ownership constrain the actual SQL query. A write locks the visible issue
before incrementing its version. Each version has one human message and one
event. Their sequence comes from that version, so concurrent writes serialize
per issue. Transaction commit precedes success responses. Offset pagination
is bounded and deterministic for a fixed dataset; new issues can shift pages.

```mermaid
erDiagram
  USERS ||--o{ MEMBERSHIPS : joins
  ORGANIZATIONS ||--o{ MEMBERSHIPS : includes
  MEMBERSHIPS ||--o{ ISSUES : reports
  ISSUES ||--|{ ISSUE_MESSAGES : contains
  ISSUES ||--|{ ISSUE_EVENTS : records
  MEMBERSHIPS ||--o{ ISSUE_MESSAGES : authors
  MEMBERSHIPS ||--o{ ISSUE_EVENTS : acts
```

Composite foreign keys include organization ID for parent and actor.
Deactivate identities instead of cascading away history. The API provides no
audit editor. Database administrators retain physical control of records.

## CollectCRM and isolated candidate execution

```mermaid
flowchart LR
    Operator --> Inspector --> DemoAPI[CollectCRM] --> CRMDB[(CRM PostgreSQL)]
    Inspector -->|Read only| CRMDB
    Operator --> Controller
    Repository -->|Exact export list| Snapshot
    Controller --> Snapshot
    Snapshot -->|Read only| Candidate
    Controller -->|Docker CLI| Engine
    subgraph Isolated internal network
        Verifier -->|HTTP| Candidate
        Candidate -->|Limited role| TemporaryDB[(Synthetic PostgreSQL)]
        Bootstrap --> TemporaryDB
    end
    Verifier -->|Report and exit code| Controller --> Artifacts
```

The ResolveOS web process has no execution route or daemon access. The sample
application has a separate entry point, storage, credentials, migration tree
and Compose project. Its customer and agent relationships feed payments, calls
and activities. Calls reference a versioned approved policy. The controller
stores execution evidence outside both databases and accepts an optional
issue UUID. The CLI is operator-only. Verify issue access by
organization and permission before scheduling. Record evidence references in
authoritative events after verification.

## Memory storage and retrieval

```mermaid
flowchart LR
  API[FastAPI] --> Issues[Issue service] --> DB[(PostgreSQL + pgvector)]
  Operator --> Manager[MemoryManager]
  Agent[ResolveCore] --> Manager
  Manager --> Access[Membership and issue visibility]
  Access --> Core --> DB
  Access --> Recall --> DB
  Access --> Archive --> DB
  Access --> Evidence --> DB
  CRM[Reviewed CRM documents] --> Archive
  Diagnostics[Trusted diagnostic excerpts and controller records] --> Evidence
  Recall --> Retrieval
  Archive --> Retrieval
  Encoder[Local CPU embeddings] --> Retrieval
  Retrieval --> Context
  Core --> Context
```

[ResolveMemory](MEMORY_ARCHITECTURE.md) checks the same issue boundaries as
the API. Message writes are independent of vector indexing. Context eviction
leaves authoritative history intact. Research adaptations, operator restrictions
and measured results are documented separately.

## Investigation and tool execution

[ResolveCore](AGENT_ARCHITECTURE.md) adds one bounded investigation driver
inside the monolith. The API and operator CLI share the same lifecycle.
Structured model proposals pass through deterministic authorization, scope,
revision, evidence and budget checks. Only the backend observes tool results.
ResolveMemory remains the source of recall. Issue status stays independent
of run completion.

Revision 0003 adds scoped agent_runs, agent_actions, agent_events and
agent_interrupts plus the resolve_graph checkpoint schema. The journal owns
execution state and decisions. The checkpoint holds a scheduling cursor.
See [execution and recovery](../engineering/AGENT_EXECUTION.md) and
[measured contract results](../evaluation/AGENT_EVALUATION.md). The optional
[Groq routing diagram](../intelligence/MULTI_MODEL.md) shows conditional screening,
planning and independent verification. The host ledger coordinates
request reservations across local workers while domain changes continue
to use the original PostgreSQL transactions.

## Software repair and verification

[ResolveEngine](ENGINEERING_ARCHITECTURE.md) adds scoped repair actions
to the same graph. Revision 0004 links each immutable attempt to the
proposing action, and each protected execution to a committed reservation.
Controller work runs outside the issue lock. The result transaction
rechecks current scope, source, deadline and evidence. A separate operator
transaction reserves a draft PR after independent and patch-bound human
review. The checkpoint contains no source, diff or GitHub credential.

## Proposed extensions

```mermaid
flowchart LR
  Issue --> Worker --> Planner
  Planner <--> Memory
  Planner --> PermissionGate --> Tool --> Sandbox
  Sandbox --> Evidence --> Verification --> Service --> Issue
  ResolveBench --> Worker
  ResolveBench --> Verification
```

ResolveCore resumes graphs by run and checkpoint. The agent registry checks
delegation and budgets. Product and engineering services validate authority
and approvals before effects. The native worker can resume eligible graph threads.
Reuse the separate, ephemeral sample_crm/ sandbox after verifying its scoped credentials,
limited resources, restricted egress and absence of production access or host socket. Treat
its results as untrusted. The NiceGUI client calls the same API. resolvebench/
would test unseen inputs with state milestones, failure injection and regression
checks. Correlate request, tenant, issue, run and tool IDs without logging prompts.

Use tenant keys and composite issue references for issue-specific records.
Review migrations alongside the features that own these records.

* **Authoritative state** includes runs, classification history, versioned PRDs,
  conflicts, approval requests, decisions and tickets. ResolveFlow persists follow-up jobs,
  notifications and resolution evidence. The lifecycle after NEW includes clarification, investigation, approval,
  implementation, validation, escalation, closure and reopening.
* **Working memory** in memory/ can page structured core facts, hypotheses,
  reflections and relevant recall into a bounded context. A belief grants no
  permission and cannot establish approval, test success or PR existence.
* **History** includes ordered events, human feedback and derived recall events.
  Preserve sources when summarizing. Keep model reflections distinguishable.
* **Organizational knowledge** includes versioned archival records, provenance
  and embeddings. Filter by access before hybrid text/vector retrieval and
  check freshness and contradictions.
* **External evidence** includes tool executions, test results and source
  artifacts linked to runs and issues. Validate outcomes through services.
  Track evaluation runs, token counts and costs separately from business facts.
