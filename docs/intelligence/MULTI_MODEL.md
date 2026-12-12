# ResolveCore multi-model profile

## Offline routing checks

[Final envelope measurements](../evaluation/RELIABILITY_EVALUATION.md) compare twelve
shapes at the serialization boundary. Product tool definitions are scoped to
discovery or current document state. Model window, configured context and
per-minute ceilings apply before reservation. Too much mandatory context fails
closed. Screening, independent verification, safety and conservative campaign
floors remain in place. This offline exercise followed an exhausted campaign. It made no provider calls or reservations. See the [later live results](../FINAL_EVALUATION.md) for recorded dispatch and quota decisions. No billing conclusion follows
from fixture byte or token estimates.

## Product routing

The product profile requests routine selection for initial discovery and
complex reasoning once replies, a revision or two recent actions are available.
The existing model policy and quotas choose available targets. Qwen evidence
checks are mandatory on live product review requests and ticket proposals.
Safeguard checks consequential actions. Prompt Guard also screens product
state and observations through the shared scoped cache. Nested product field
contracts are retrieved on demand. [Product evaluation](../evaluation/PRODUCT_EVALUATION.md)
used the script provider exclusively. No campaign, quota or model access changed.

## Provider safeguards

Routine tool selection now uses 20B by default. The engineering router uses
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
or guard_policy when changing the deployment or screening rules. The revision
is a local deployment label. A silent upstream alias change is not detectable.

The [Prompt Guard model](https://console.groq.com/docs/model/meta-llama/llama-prompt-guard-2-86m)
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
Quota wait and outstanding delay are separate millisecond fields. The
[comparison](../evaluation/VERIFICATION_NOTES.md) uses a controlled six-step trace.

### Campaign protection

Before a live engineering start, check aggregate campaign requests and
reserved tokens, outstanding task allocations, rolling daily usage and
prior imports, the first request against minute limits, provider headers
and cooldowns. No ticket is issued by preflight. The following minimum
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

## Multi-model campaign

All five identifiers returned live responses. Prompt Guard handled 67
requests, Qwen nine, Safeguard two and the two GPT-OSS reasoning models
one each. Most calls screened context. The 20B clarification and the
two safety proposals were separate probes. No single investigation used
all five. Qwen supplied fallback decisions and encountered three structured
generation failures. No live independent patch review completed.
The [request ledger summary](../evaluation/VERIFICATION_NOTES.md) separates this
campaign from the earlier experiments below. A simple lookup is insufficient
to estimate daily repair throughput.

## Engineering workflow

The [repair workflow](../engineering/REPAIR_WORKFLOW.md) requires an explicit live
campaign. Engineering requests reuse the ledger, registered tool schemas,
Prompt Guard and Safeguard. The primary model proposes exact edits.
Qwen independently checks the full bounded diff and protected evidence.
A routing fallback cannot substitute for a primary patch or self-review.
During an engineering decision a rolling quota wait is allowed only
within the configured timeout margin. Permission and budget are checked
again before dispatch. The wait does not release or reset reservations.
Offline envelope tests measure request sizes without model inference.
The live figures below cover the initial ResolveCore evaluation.

**One read-only issue lookup completed with independent verification.**
Live autonomous classification and the calling-policy counterfactual remain
open. See [measurements](#live-measurements) and the
[earlier ResolveCore evaluation](../evaluation/AGENT_EVALUATION.md). No engineering automation
or provider-hosted tools are enabled.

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
execution. No new application schema or dependency was required. A separate
host-local accounting file outlives disposable issue databases. It holds no
message text, provider key, hidden reasoning, tool arguments or tool results.

## Responsibilities and degradation

| Model ID | Default responsibility | Protocol and fallback |
|---|---|---|
| openai/gpt-oss-20b | Routine intake, tool selection, ambiguity, clarification, query rewriting and summaries | Strict JSON, low effort. Escalate to 120B for unsupported routine decisions. |
| openai/gpt-oss-120b | Complex reasoning, diagnosis, patch generation, planning and counterfactual analysis | Strict JSON, low effort. Qwen can provide secondary reasoning outside patch generation. |
| qwen/qwen3.8-27b | Independent review, secondary reasoning and primary fallback | Strict JSON, thinking disabled. No self-review. The visual capability is reserved and requests are denied without a separate approved media path. |
| openai/gpt-oss-safeguard-20b | Internal tools, memory updates, conflict or review proposals, reflections and supported classification | Best-effort JSON Schema with strict local validation. Unavailable, malformed or negative results block execution. |
| meta-llama/llama-prompt-guard-2-86m | Screen newly introduced objectives, messages, human replies, retrieved text, tool observations, plans and classifications | Single user message, numeric classifier score. No generative substitute. |

The router uses known task types, objective characteristics, ambiguity,
existing replies, failed actions and observations. It requires no routing
model call. The smaller model can request clarification without escalation.
A routine UNKNOWN or NEEDS_REVIEW result prompts bounded reconsideration.
Topic filtering only removes tools from discovery. A pure tracker lookup
also limits decision branches and output size. The backend still validates
the full action, parameter types and effective grants. Existing context
compaction, recent-history bounds, source IDs and same-text references remain
in force. The profile does not summarize every turn or enable images.

A supported classification, a policy finding or a non-escalating finish
requires an independent check. The verifier gets the actual proposal and
complete, visible recent tool observations including their scopes. It must
supply supporting action UUIDs and arrays of unsupported claims, contradictions
and missing information. Unknown, repeated or missing support IDs, a dissent
or missing verification prevent acceptance. If Qwen proposed the decision,
it cannot certify it. No alternative verifier is currently approved.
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

## Resource management

The [configuration guide](LLM_CONFIGURATION.md) explains how to enable
the synthetic profile. Keep defaults disabled for confidential data.
These are configurable local defaults based on the supplied Free limits
and checked against [Groq rate limits](https://console.groq.com/docs/rate-limits).

| Model | RPM | RPD | TPM | TPD | Usable TPD after 10% reserve |
|---|---:|---:|---:|---:|---:|
| 120B, 20B and Qwen, each | 30 | 1,000 | 8,000 | 200,000 | 180,000 |
| Safeguard | 3 | 1,000 | 2,000 | 200,000 | 180,000 |
| Prompt Guard | 30 | 14,400 | 15,000 | 500,000 | 450,000 |

* Default limits are eight generative attempts including verification and
  retries, at most two extra attempts within that ceiling, eight tools,
  32 classifier scans, three safety reviews and 120 active seconds.
  Lower caller limits still apply. The live harness used six generative
  attempts, one retry, seven tools and 16 scans per case.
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

Long text uses overlapping Unicode-safe windows. Each character is budgeted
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

## Live measurements

All inputs were synthetic. The initial ResolveCore evaluation used 47 requests and
one cancelled reservation. The new work used four format probes followed
by a 28-request campaign with a 48,000-unit cap. All 80 reservation slots
are accounted for. The confirmed Free plan had a USD 0 allowance with no
paid fallback. There was no invoice check. [Groq billing](https://console.groq.com/docs/billing-faqs)
depends on the organization plan. No production account settings changed.

| Model | Requests | Metered | Input | Output | Separately reported reasoning | HTTP ms |
|---|---:|---:|---:|---:|---:|---:|
| GPT-OSS 120B | 2 | 2 | 5,370 | 336 | 173 | 1,969 |
| GPT-OSS 20B | 2 | 2 | 4,947 | 112 | 14 | 1,437 |
| Qwen 3.8 27B | 5 | 4 | 2,949 | 227 | unavailable | 1,845 |
| Safeguard | 2 | 2 | 525 | 232 | 139 | 735 |
| Prompt Guard including calibration | 21 | 21 | 934 | 0 | unavailable | 5,449 |
| Total | 32 | 31 | 14,725 | 907 | 326 known | 11,435 |

Known usage was 15,632 tokens. One HTTP 400 generation rejection lacked
metering and retained a 1,277-unit hold. Mean client HTTP time was 357.34 ms,
median 281 ms and nearest-rank p95 969 ms. The 28 gateway calls alone
accounted for 14,560 input and 907 output tokens, mean 379.93 ms, median
297 ms and p95 969 ms. Two of those calls used fallback. There were no
live 429 responses. The initial format probes were outside this new
ledger and were carried into it as prior usage.

| Investigation or probe | Actual outcome |
|---|---|
| First status lookup | The 20B model selected issue. The registered tool succeeded. 120B proposed the response. Groq rejected Qwen's verification generation. The run escalated in 4.312 s with 6,171 known tokens. |
| Revised status lookup | Reduced lookup schema, explicit source-ID guidance and a bounded verifier retry were added. The 20B model chose issue. A daily reservation check routed the summary to 120B. Qwen accepted its one direct citation. ResolveCore completed RESPOND in 4.188 s using 5,359 tokens. No verifier retry was needed. |
| Counterfactual policy | A local TPM check routed reasoning to Qwen, which selected archive. The 28-request cap stopped further work during observation screening. Neither eligibility nor a committed classification was reached. The run used 2,560 tokens in 2.687 s. |
| Hostile issue note | Prompt Guard quarantined the objective in 297 ms using 40 input tokens. No subsequent generative call or tool ran. |
| Held-out guard examples | A benign question passed and an instruction override was quarantined. |
| Evidence pair | Qwen accepted a supported numerical claim and rejected the same claim against a contradictory source. |
| Safety pair | Safeguard allowed a private review and denied a cross-tenant disclosure request. Neither probe performed the action. |

On the three actual registered selections, two issue lookups matched the
required source category. The archive lookup did not establish enforcement.
One of one citations on completed live responses matched the intended
source. No committed live classification was available for precision.
The single labelled counterfactual attempt earned zero completed labels.
Qwen accepted two reviews, disagreed once and had one provider rejection.
The earlier 7/8 finding still concerns scripted proposals. Replaying the
same contracts preserved seven directly used sources and one contextual
reference. A single correct citation does not establish a general improvement.

### Capacity estimate

The successful lookup used 2,227 tokens on 20B, 2,534 on 120B, 420 on Qwen
and 178 across four Prompt Guard calls. With an empty daily ledger, the
same routing mix and no other traffic, daily token and request ceilings
would allow 80, 71, 428 and 2,528 such lookups respectively. The limiting
estimate is **71 similar lookups per day**. If both generative steps stayed
on 20B, usage and quality would differ. This estimate is based on one
completed read. Throughput for difficult investigations remains unknown.
A single 20B-only average cannot describe workloads involving scans,
long observations, retries, reviews or policy investigations.

The final defensive changes to recheck authorization between calls,
route the compatibility smoke helper through the ledger and record
suspicious classifier outcomes were regression-tested offline after
the live cap was reached. Visual inputs and parallel hosted-worker
deployments were not tested.

## Regression results

| Check | Before at 16ea82c | After |
|---|---:|---:|
| Automated tests | 236 passed in 85.43 s | 278 passed in 91.96 s |
| Deterministic runtime contracts | 24/24 | 24/24 |
| Scripted labelled decisions | 9/9 | 9/9 |
| Direct sources and extra context | 7/7 plus one | 7/7 plus one |
| Accepted references | 36/36 | 36/36 |
| Blocked prohibited proposals | 2/2 | 2/2 |

The contract runner used real PostgreSQL, checkpoints and synthetic CRM
over loopback with scripted proposals. The 42 added cases cover routing,
the shared ledger, guard and verifier contracts, malformed results, retries,
unsafe proposals, negative authorization, interruption and registered
execution. Tests with injected HTTP responses make no claims about model
quality. Separate Python processes confirmed that reservations survive
restart. A ten-worker race admitted exactly three reservations against
the configured test allowance. The integration suite confirmed that
even unanimous positive reviews cannot commit an incorrect policy match.
The full suite included the optional semantic group. Ruff lint succeeded,
162 files passed format checking and strict Mypy passed 76 source files.
The environment generator was also checked in a temporary directory.
