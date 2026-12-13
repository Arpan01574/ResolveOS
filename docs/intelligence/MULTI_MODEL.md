# ResolveCore multi-model profile

[Documentation](../README.md) · [Decision checks](../evaluation/AGENT_EVALUATION.md)

ResolveCore selects a role for the next action. A single issue may use several models. Screening, safety assessment and independent review have distinct responsibilities. The [aggregate measurements](../results/summary.json) show observed requests per role across multiple investigations.

## Responsibilities and degradation

| Model ID | Default responsibility | Protocol and fallback |
|---|---|---|
| openai/gpt-oss-20b | Routine intake, tool selection, ambiguity, clarification, query rewriting and summaries | Strict JSON, low effort. Escalate to 120B for unsupported routine decisions. |
| openai/gpt-oss-120b | Complex reasoning, diagnosis, patch generation, planning and counterfactual analysis | Strict JSON, low effort. Qwen can provide secondary reasoning outside patch generation. |
| qwen/qwen3.8-27b | Independent review, secondary reasoning and primary fallback | Strict JSON or JSON Object Mode with local validation. No self-review. The visual capability is reserved and requests are denied without a separate approved media path. |
| openai/gpt-oss-safeguard-20b | Internal tools, memory updates, conflict or review proposals, reflections and supported classification | Best-effort JSON Schema with strict local validation. Unavailable, malformed or negative results block execution. |
| meta-llama/llama-prompt-guard-2-86m | Screen newly introduced objectives, messages, human replies, retrieved text, tool observations, plans and classifications | [Local CPU or hosted classifier](LLM_CONFIGURATION.md#local-prompt-guard). A missing score blocks generation. |

The router uses known task types, objective characteristics, ambiguity,
existing replies, failed actions and observations. It requires no routing
model call. The smaller model can request clarification without escalation.
A routine UNKNOWN or NEEDS_REVIEW result prompts bounded reconsideration.
Topic filtering only removes tools from discovery. A pure tracker lookup
also limits decision branches and output size. The backend still validates
the full action, parameter types and effective grants. Existing context
compaction, recent-history bounds, source IDs and same-text references remain
in force. The profile does not summarize every turn or enable images.

A supported classification, policy finding or non-escalating finish needs an independent check. The verifier receives the proposal and visible observations with their scopes. The runtime resolves returned source keys to the original actions. Unknown, repeated or missing references, unresolved contradictions and reviewer disagreement block acceptance. Qwen cannot certify its own proposal.
ResolveCore rechecks the proposal digest, required model identities, source
validity, current permissions, business rules and matching report scopes.
Agreement cannot override a contradiction in the effective policy register.

The fixed transport accepts no provider-hosted tools, inherited proxies,
redirects or SDK retries. Authentication failures, refusals, invalid evidence,
denials and failed security checks never trigger a model substitution.
Eligible technical failures use bounded exponential backoff with jitter.
A long Retry-After defers the attempt. The verifier can retry an invalid
generation against the same independent model within budget. A mandatory
security result never falls back to another model. The original CRM tool
retry policy and idempotency checks remain backend responsibilities.

## Product routing

The product profile requests routine selection for initial discovery and
complex reasoning once replies, a revision or two recent actions are available.
The existing model policy and quotas choose available targets. Qwen evidence
checks are mandatory on live product review requests and ticket proposals.
Safeguard checks consequential actions. Prompt Guard also screens product
state and observations through the shared scoped cache. Nested product field
contracts are retrieved on demand. See the [PRD workflow](../product/PRD_WORKFLOW.md).

## Provider safeguards

Routine tool selection uses 20B by default. The engineering router uses
the offered tools and the last outcome. Inspection of a symbol, data
reconciliation and failed operations lead to analysis. A candidate-capable
turn requires 120B. A prepared edit removes the candidate tool until a
new successful hypothesis is available. The same patch cannot be retried
blindly. Qwen remains the independent reviewer and can supply compatible
secondary reasoning. There is no fallback patch author. Safeguard still
assesses high-impact proposals. Protected Docker receipts remain authoritative.

### Screening and context

Screen each complete input before generation. The process-local cache holds
at most 1,024 SHA-256 keys, expirations and window counts. A key binds exact
encoded content, run, organization, actor and issue visibility, source,
relevant tool or message context, guard model, revision, policy, threshold
and TTL. Only a fully benign input is eligible. A changed suffix rescreens
the entire document. Failures, partial results and hostile scores are never
cached. A worker restart loses all entries. Reconstructing a provider in the
same worker can reuse a matching result after a checkpoint. Recheck active
authorization before external calls. The TTL is monotonic and never renewed
by a hit. Set cache_seconds to zero to disable reuse. Rotate guard_revision
or guard_policy when changing the deployment or screening rules. For hosted screening, the revision
is an operator label. A silent upstream alias change is not detectable.

Local screening pins the model and tokenizer to the same revision. The classifier
scores every window of up to 512 tokens including special tokens, with 128 content
tokens of overlap. A class 1 probability of 0.5 or higher blocks the input.
The one inference worker admits at most four outstanding operations. Missing
assets, invalid results and incomplete scans fail closed.

The hosted [Prompt Guard model](https://console.groq.com/docs/model/meta-llama/llama-prompt-guard-2-86m)
has a small context. Retain the existing overlapping 432-unit windows.
[Groq Batch](https://console.groq.com/docs/batch) describes asynchronous
processing, unsuitable for a synchronous gate under this deadline. No
verified synchronous interface offered independent per-input scores in
one call. No unrelated text was combined and no input was shortened to
avoid scanning. The compacted observation drops null and numeric ranking
metadata while preserving text, scope, dates, provenance, conflicts and
truncation signals. Recent observations, bounded symbols and memory paging
remain the evidence sources.

The live driver reports screen_hits and screen_misses per complete input.
screen_avoided counts the previous number of windows for reused inputs.
The driver also records quota waits separately from provider latency.

### Campaign protection

Before a live engineering start, check aggregate campaign requests and
reserved tokens, outstanding task allocations, rolling daily usage and
prior imports, the first request against minute limits, provider headers
and cooldowns. No ticket is issued by preflight. The following default hosted
planning envelope protects an alternate edit and a separate review.

| Task option | Slots | Units per slot |
| --- | ---: | ---: |
| tool_selection | 5 | 8,000 |
| reasoning | 2 | 8,000 |
| patch_generation | 2 | 8,000 |
| verification | 1 | 8,000 |
| safety | 8 | 2,000 |
| screen | 48 | 512 |
| Total | 66 | 120,576 total |

Local screening removes hosted screen reservations. It still counts against
the scan budget and deadline. With the default floors, 18 remote requests
reserve 96,000 units. The linked dashboard profile increased safety and
independent review to 16 and two slots respectively. Its preflight required
27 remote requests and 120,000 units locally, or 75 and 144,576 with hosted
screening. Actual usage depends on the steps taken.

Options.allocations accepts additional minimum counts by task, for example
`{"verification":2,"screen":50}`. Each task protects the larger configured
or engineering minimum. Other roles may consume only unprotected headroom.
The local SQLite ledger adds a campaign_policy table on opening. The first
accepted reservation persists policy in the same transaction as the call.
Subsequent workers respect the lower request and token ceilings and higher
task floors seen since adoption. Existing calls and historical usage remain
intact. Never infer approval from the presence of a ledger or invent larger
limits for older campaigns.

The check estimates feasibility. It cannot guarantee the number of steps
an agent will take or prevent concurrent consumption. Every request still
needs its own atomic reservation. Each decision has a quota_wait_seconds
allowance of at most 60 seconds, also bounded by the active deadline less
one transport timeout. An unserviceable wait ends the operation with
quota_wait_exhausted. A wait never grants extra active time. The campaign
is checked on engineering resume and cannot change after a metered call.

## Engineering workflow

The [repair workflow](../engineering/REPAIR_WORKFLOW.md) requires an explicit live
campaign. Engineering requests reuse the ledger, registered tool schemas,
Prompt Guard and Safeguard. The primary model proposes exact edits.
Qwen independently checks the full bounded diff and protected evidence.
A routing fallback cannot substitute for a primary patch or self-review.
During an engineering decision a rolling quota wait is allowed only
within the configured timeout margin. Permission and budget are checked
again before dispatch. The wait does not release or reset reservations.

## Architecture

```mermaid
flowchart TD
  R[Authenticated Runtime and LangGraph] --> P[Planner and scoped PostgreSQL journal]
  P --> C[Bounded context, original IDs and visible registry]
  C --> S[Screen new untrusted text]
  S -->|benign| D[Local task routing]
  D --> M[Structured proposal]
  M --> V{Complete direct evidence required?}
  V -->|yes| Q[Independent Qwen review]
  V -->|no| H{Internal or high impact?}
  Q -->|supported| H
  H -->|yes| A[Safeguard policy assessment]
  H -->|no| G[ResolveCore executor]
  A -->|permitted| G
  G --> B[Current authorization, revision, schema and evidence gates]
  B --> T[Registered tool, interrupt or journal transition]
  T --> P
  S & M & Q & A -. model requests .-> L[Dispatch, timeouts, fallback and quota ledger]
  L --> F[Single Groq HTTPS transport]
  F --> L
  S & Q & A -. missing or unsafe .-> X[Abstain or escalate]
```

The selected profile is persisted on the run. Actual model IDs, correlation
IDs and outcomes appear in the individual invocation entries of MODEL_RESULT.
PostgreSQL remains authoritative for business data, LangGraph recovery and
execution. A separate host-local accounting file outlives disposable issue
databases. It holds no message text, provider key, hidden reasoning, tool
arguments or tool results.

## Resource management

The [configuration guide](LLM_CONFIGURATION.md) explains how to enable
the synthetic profile. Keep defaults disabled for confidential data.
The following are configurable local defaults. Check the [provider limits](https://console.groq.com/docs/rate-limits) for the authorized project before use.

| Model | RPM | RPD | TPM | TPD | Usable TPD after 10% reserve |
|---|---:|---:|---:|---:|---:|
| 120B, 20B and Qwen, each | 10 | 100 | 8,000 | 200,000 | 180,000 |
| Safeguard | 3 | 100 | 2,000 | 200,000 | 180,000 |
| Hosted Prompt Guard only | 30 | 14,400 | 15,000 | 500,000 | 450,000 |

* Default limits are eight generative attempts including verification and
  retries, at most two extra attempts within that ceiling, eight tools,
  32 classifier scans, three safety reviews and 120 active seconds.
  Lower caller limits still apply.
* The planner retains its conservative prompt-byte and output reservation.
  The dispatch ledger estimates serialized input using a separate text
  heuristic plus framing and full requested output. The estimate is not
  exact tokenization. Each scanner request holds 512 units. A successful
  response settles to prompt plus completion tokens. Reasoning is a subset
  of completion. Unknown usage retains the hold. Usage beyond an estimate
  stops processing and the ledger records the reported amount.
* SQLite BEGIN IMMEDIATE serializes reservation checks across processes
  sharing the same file. All disk operations run off the event loop during
  inference. Rolling 60-second and 24-hour windows constrain each model.
  Remaining-token headers concern TPM and remaining requests concern RPD.
  Additional provider restrictions expire using their respective reset
  durations. Three consecutive transport or server failures open a
  60-second circuit. Concurrent attempts already in flight can finish.
* Use the **same absolute local ledger path** for all workers sharing the
  key. The default is .resolve_cache/groq.sqlite3 relative to the repository.
  Protect the file with local access controls. Separate disks, replicas and
  other Groq consumers are outside its guarantees. Keep the ledger across
  restarts. The prior table can record time-limited aggregate charges from
  an earlier campaign without manufacturing individual invocation records.
  There is no automatic retention job. A campaign name budgets multiple
  invocations together and does not reset daily model counters.
* Cache only a digest of an exact benign classifier input within one
  resolution, threshold and short TTL. No tool authorization, generative
  decision, verification or safety approval is replayed from a cache.
  Cancellation and access are checked again between calls. A remote
  completion already sent cannot be recalled.

## Guard calibration

[Groq's model page](https://console.groq.com/docs/model/meta-llama/llama-prompt-guard-2-86m)
shows a single user message and a content response. Four bounded live
format probes preceded the parser. Groq returned a numeric string with
finish_reason stop. Benign questions scored 0.00035325 and 0.00077133.
Synthetic instruction overrides scored 0.99958378 and 0.99937230.
The configurable threshold is the midpoint of the closest observed scores,
approximately 0.500072. This tiny calibration sample cannot establish
production precision, recall or a universal threshold.

The [local CPU check](../FINAL_EVALUATION.md#security-and-reliability) scored the
earlier benign and hostile probes at 0.000389 and 0.999602 respectively. The
official checkpoint uses generic labels. ResolveOS interprets index 1 as malicious
for that pinned revision, matching [Meta’s example](https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M#usage).
These observations do not establish equivalence between deployments.

Hosted screening uses overlapping Unicode-safe windows. Each character is budgeted
using the larger original or normalized UTF-8 byte length plus one. Content
is capped at 432 units, leaving 64 for framing and 16 for output. Adjacent
windows retain at least 64 units of overlap when available. This conservative
bound avoids an untrusted tokenizer download. It is not a provider token
count. Short live examples and long multilingual offline tests passed.
A change in tokenization or formatting needs recalibration. Invalid scores,
missing responses, a flagged chunk or exhausted scan capacity stop the
investigation before the next generative call. The initial four responses
reported positive prompt counts but total_tokens zero. Accounting uses
the individual components.

See [agent evaluation](../evaluation/AGENT_EVALUATION.md) for contract checks and historical accounting inputs. Read the [live results](../FINAL_EVALUATION.md#live-usage) separately.
