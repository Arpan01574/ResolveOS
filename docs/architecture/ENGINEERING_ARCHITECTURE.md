# ResolveEngine architecture

[Documentation](../README.md) · [Architecture](../README.md#architecture)

ResolveEngine extends a ResolveCore run. Only the operator or an authenticated engineer or administrator can start one with a specific objective. Normal runs retain their original tools. The [repair workflow](../engineering/REPAIR_WORKFLOW.md) describes setup and recovery. The [engineering evaluation](../evaluation/ENGINEERING_EVALUATION.md) covers protected workflows and the limits of the live investigation.

```mermaid
flowchart TD
  A[Authenticated API or operator] --> B[ResolveCore lifecycle and scoped issue lock]
  B --> C[PostgreSQL run, actions, events and interrupts]
  B --> D[LangGraph decide, execute, wait and advance]
  D <--> M[ResolveMemory]
  D <--> G[Metered Groq Free gateway]
  D --> E[Capability and evidence checks]
  E --> F[Approved snapshot and AST index]
  F --> H[Cited hypothesis and exact edits]
  H --> I[Independent workspace]
  E --> J[Durable sandbox reservation]
  I --> J
  J --> K[Docker controller and protected HTTP evaluator]
  K --> L[Recheck artifacts and compare baseline with candidate]
  L -->|failure| M
  M -->|reflection and revised cause| D
  L -->|verified| Q[Independent review and safety assessment]
  Q --> R[Human interrupt bound to patch and destination]
  R -->|approved| P[Operator publication reservation]
  P --> T[GitHub draft PR and read-only reconciliation]
  L -->|blocked| U[Engineering handoff]
```

## Ownership and persistence

Revision 0004 adds four tables. Each has organization, issue, actor, identifier and creation time. Composite foreign keys enforce tenant-local references to issues, memberships, runs, actions, interrupts and related engineering rows. Services additionally match the specific run, investigation and workspace. For the deployment owner and runtime roles, 0004 grants SELECT and INSERT and limits UPDATE to publication status and outcome. No runtime DELETE or schema ownership is required. Downgrade refuses to discard investigations.

| Table | Invariant |
| --- | --- |
| engineering_investigations | One per agent run. The row captures repository, source digest, profile, observed and expected behavior, scope, fixture version and profile version. |
| engineering_attempts | The proposing action is the ID. Attempt numbers 1–3 and candidate digests are unique per investigation. Each workspace is unique. Exact proposal, model, issue version, hypothesis, evidence, patch digest and diff are retained. |
| engineering_verifications | One immutable receipt per workspace and investigation. The reserved action ID becomes the controller execution ID. A null attempt denotes the original baseline. |
| engineering_publications | One interrupt and binding per attempt. The original preview, target and independent assessment survive updates to delivery state and remote observations. |

The action journal preserves localization results and successive proposals. ResolveMemory stores hypotheses as unverified records, execution evidence by digest, failed attempts and explicit reflections. An unsuccessful candidate rejects its associated hypothesis as insufficient for that repair. Earlier proposals remain inspectable. No automatic organization-wide learning or closure occurs.

## Source access

The initial registry binds one organization to the CollectCRM export pinned by digest. It supports reviewed variations with the same export layout. A differently structured repository needs a reviewed export and execution profile. The model cannot name a checkout root, owner, actor, suite or branch. The exported files, editable application paths, 64 KiB file ceiling and non-link checks come from sandbox/workspace.py.

The index parses source without importing it. It bounds token count, operators, AST nodes, nesting and symbols, and caches 64 path and content pairs. Results carry the source hash and snapshot revision. Replacing a file triggers fresh parsing for its new content. Lexical matches across paths, qualified names, bodies and symptom terms produce candidate regions. Static caller matches include nested functions and may conflate same-named functions. Decorators, aliasing, dispatch at runtime and generated SQL require human or model investigation.

## Registered actions

All nine additions require the delegated repair capability and the active engineering role. Inputs use closed Pydantic schemas. The existing observation envelope carries screened, untrusted data and marks truncation. Dispatch has an eight-second local handler ceiling and a 4,800-byte observation bound. Controller execution is a separate journaled operation with a deadline. Existing repo_files, repo_metadata, repo_search, repo_read, memory, CRM, policy and clarification tools are reused.

| Tool | Risk and effect | Result and replay behavior |
| --- | --- | --- |
| overview | Internal read | Export paths, sizes, editability, entry point and digest |
| localize | Internal read | Ranked symbols, matched terms, lines and uncertainty |
| inspect_symbol | Internal read | Bounded body, signature, imports, calls and possible callers |
| hypothesis | High, memory write | Valid source citation, region, cause, counterevidence, uncertainty and reproduction proposal |
| candidate | High, workspace write | Original baseline, cited hypothesis and exact replacements. Stable workspace per action and no repeat candidate digest |
| candidate_diff | Internal read | Revalidated latest candidate and exact diff |
| reproduce | High, isolated execution | Reserve a clean baseline using the approved profile |
| verify_candidate | High, isolated execution | Reserve once for a matching attempt after reproduction |
| patch_review | High, review request | Independently checked packet and one human interrupt |

Every action has an ID and scope. A failed verification can be a successful observation. Only the assessment decides repair status. An interruption after reservation recovers the exact persisted receipt or records uncertainty. No model has a publish tool.

## Model and verification boundaries

The engineering prompt uses the existing decision schema, session, quota ledger and guard. Primary reasoning handles repair decisions. Only a primary candidate is eligible. Qwen independently evaluates the exact diff against the problem, supplied specification, bounded evidence, scope, risks and protected result. A missing, unfavorable or mismatched assessment blocks the human publication path. Safeguard evaluates high-risk proposals. See [model roles](../intelligence/MULTI_MODEL.md). No fixture patch or expected evaluator value enters production instructions.

Profile selection belongs to the authorized investigator. The dashboard and date profiles retain the common regression checks. The combined profile requires both areas. Passing a targeted profile does not establish the status of untested behavior. An uncovered variation can use investigate_only. The controller resolves local image IDs and uses those IDs for the synthetic store, seed, runner and verifier. The verifier stays outside the read-only candidate mount. Baseline and candidate must match those identities. A host operator is trusted to administer the image store, artifacts and database. Local files are not cryptographic attestations.

The evaluator must produce matched booleans and exit status, a complete untruncated typed observation for each target, durable diff and logs, and clean teardown. The comparison requires a genuine target failure, preserves all previously passing checks, and rejects remaining failures or regressions. Missing or stale artifacts revoke current eligibility. The historical receipt remains. Timeout, rejected, cancelled, unknown and infrastructure outcomes cannot authorize a repair.
