# ResolveProduct architecture

[Documentation](../README.md) · [Architecture](../README.md#architecture)

ResolveProduct adds product discovery and controlled engineering intake to the existing
Python monolith. See [operations](../product/PRD_WORKFLOW.md), [governance](../product/PRODUCT_GOVERNANCE.md)
and [measured scenarios](../evaluation/PRODUCT_EVALUATION.md).

```mermaid
flowchart TD
    A[Authenticated issue and messages] --> B[ResolveCore LangGraph run]
    B <--> C[PostgresSaver and action journal]
    B <--> M[ResolveMemory records, evidence and archive]
    B <--> G[Metered model gateway]
    B --> T[ResolveGuard scoped tool registry]
    T --> R[CollectCRM API, business documents and approved source reads]
    R --> C
    T --> D[Typed draft and readiness checks]
    D --> V[Immutable PRD revisions]
    V --> I[Human review interrupt]
    M --> X[Scope conflicts]
    X --> H[Assigned human decision]
    H --> V
    I --> H
    H --> P[Approved revision]
    P --> Q[Validated engineering plan]
    Q --> E[Engineer confirms exact plan and earlier work]
    E --> K[Open tickets, dependency edges and handoff]
```

The graph can ask, investigate, revise, reclassify, stop at existing functionality
or escalate. No questionnaire runs before tool selection. The ordinary conversation,
questions, archive, duplicates, policy, eligibility and productivity tools remain
available subject to delegation. Feasibility uses the read-only CollectCRM snapshot
tools shared with engineering. A file inventory proves availability of that snapshot.
It cannot certify implementation effort, correctness or performance. The product
profile excludes patch, execution and publication capabilities.

## Registry and context

All four operations require the explicit product capability on an engineer or
admin run. Each takes a validated Pydantic input and emits a bounded untrusted
ResolveCore Observation. The default timeout is eight seconds and the limit is
4,800 encoded bytes. Reads are repeatable. The action journal prevents repeated
writes on checkpoint replay. A fresh edit needs the next expected version.

| Tool | Input and result | Risk and effect |
| --- | --- | --- |
| product_inspect | Inspect returns readiness, schema, section, comparison, conflicts, trace or tickets. Long values page by character offset | Internal read |
| product_edit | Edit merges supplied sections and returns revision, digest and gate findings | High, revision write plus evidence and dispute records |
| product_review | Target opens a bound PRD interrupt and returns its ID | High, review request only |
| ticket_plan | Proposal returns the validated plan digest and count | High, approval required, plan write only |

Model inputs include current state, requirements keys, warnings, references, recent
observations and a budgeted memory selection. Repeated large write arguments are
omitted from subsequent context. Nested contracts are retrieved by section from
the same schema definitions. Edits and proposals accept at most 8,000 argument
characters, other calls retain 2,000. Complete sections replace those named in
the edit. Omitted sections are preserved. Dropping a key in a supplied collection
is a proposed removal visible in the diff. The full document is capped at 64 KB.

## Data and lineage

```mermaid
erDiagram
    ISSUES ||--o| PRODUCT_INVESTIGATIONS : anchors
    AGENT_RUNS ||--o{ PRODUCT_REVISIONS : produces
    PRODUCT_INVESTIGATIONS ||--o{ PRODUCT_REVISIONS : versions
    PRODUCT_REVISIONS ||--o{ PRODUCT_RESOLUTIONS : records
    MEMORY_CONFLICTS ||--o| PRODUCT_RESOLUTIONS : decides
    PRODUCT_MANDATES ||--o{ PRODUCT_REVIEWS : authorizes
    PRODUCT_REVISIONS ||--o{ PRODUCT_REVIEWS : binds
    AGENT_INTERRUPTS ||--o| PRODUCT_REVIEWS : pauses
    PRODUCT_REVIEWS ||--o| PRODUCT_DECISIONS : receives
    PRODUCT_DECISIONS ||--o{ PRODUCT_PLANS : permits
    PRODUCT_PLANS ||--o{ ENGINEERING_TICKETS : materializes
    ENGINEERING_TICKETS ||--o{ ENGINEERING_TICKET_DEPENDENCIES : requires
```

Alembic 0005 follows 0004. These nine new tables share UUID identity, organization,
issue, actor and database timestamps. Composite keys constrain references and both
endpoints of an edge belong to the same plan. Runtime grants are SELECT and INSERT.
Downgrade refuses enrolled investigations or mandates. Test rollback only on disposable
databases. One product per issue spans successive runs. The document identity is the
investigation UUID. Immutable revisions have numbered parents, authors, reasons and
SHA-256 over sorted compact JSON including tenant, issue, product, revision, parent,
number, reason and all content. State, reviews and delivery are separate projections.

The [schemas](../../src/resolveos/product/contracts.py) define Document and Sections.
Discovery distinguishes the request, evidence-supported problem, workflow, users,
stakeholder groups, objectives, capabilities and non-goals. Solution compares keyed
options by automation, benefit, limitation, effort and tradeoff. It retains the choice,
confidence, rationale, feasibility, risks, dependencies, constraints and security.
Each keyed requirement includes a type, MoSCoW priority, objective, audience, rationale,
sources, access boundary, prerequisites, edge cases and keyed Given/When/Then checks
with verification methods. Each metric binds a population, unit, period, method and
objective. Unknown values require a measurement plan. Reported values need a matching
number in a scoped human message. Observed values are compared with a successful
productivity action, including period, population and units. Targets remain prospective.

Citations bind actual message or successful read action IDs, authors, times, digests
and relevant filters or document revisions. The approved archive is rechecked for
expiry and supersession. ResolveMemory supplies the question and answer links,
attributed requirement triples, original statements, conflict register, revision
and decision evidence. An administrator can explicitly archive approved sections
with private effective lineage. Earlier approval is historical evidence. Always read
the authoritative product head before releasing work.

## Ownership after release

[ResolveFlow](OWNERSHIP_ARCHITECTURE.md) joins released tickets and edges
to their work projections. Release can wake tracking on an enrolled issue.
An obsolete batch remains available by revision. A completion report cannot
replace a matching delivery or criterion-level assessment. No implementation
or closure runs as part of intake.
