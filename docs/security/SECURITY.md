# Security model

[Documentation](../README.md) · [Security and operations](../README.md#security-and-operations)

The [Studio role launcher](../guides/BROWSER_GUIDE.md#sign-in-as-the-right-person) is for a trusted operator with local access to the synthetic accounts. It signs in to its own loopback UI. Keep generated credentials, session storage and private operator tools off shared screens and out of the repository. For customers, provision separate identities and enforce membership through the API.

The owner dispatch endpoint accepts one preview binding and reloads scope. Worker execution requires explicit enrollment for the individual issue, matching campaign, absolute existing ledger and authorized actor. The shared question route discloses only the specific prompt to its reporter. Inspect the text before sharing. Demo profiles disable live initiation. The isolated operator command does not expose a Docker socket to the API or UI. See [current constraints](../evaluation/ACCEPTANCE.md).

Only authorized operations administrators can view the scoped [readiness diagnostics](../intelligence/LLM_CONFIGURATION.md#groq-readiness-and-accounting) in the application. A private ledger tag associates a catalog check with the credential. Keep the ledger and raw metering exports outside Git, backups intended for submission, browser payloads and prompts. A successful catalog check establishes authentication at that time. It grants no authority to change billing scope, reset usage or bypass evidence verification.

A recovery dispatch is bound to a specific terminal verifier failure, owner, campaign, issue version and cycle. The worker validates the previous decision digest, screening and required safety result, reauthorizes the exact registered CRM reads and compares current observations with the original evidence. A changed observation blocks reuse. The prior run and its verdict remain untouched. Recovery never carries an approval forward. An engineering handoff still requires a committed evidence-backed classification and separate confirmation. The [independent verifier](../intelligence/LLM_CONFIGURATION.md#linked-investigation-recovery-and-independent-checks) rejects invented, repeated or missing citations and adverse findings. Duplicate JSON keys, type coercion and missing fields cannot erase a negative assessment.

## Browser boundary

Read [the UI architecture](../architecture/UI_ARCHITECTURE.md) before changing sessions or deployment.
The local UI checks Host, Origin, HTTP form challenges, socket ownership and a bounded
server-side login. Requesters never receive staff-only receipt checks, CRM source
diffs or the member directory. Current permissions, PRD disclosure, exact approval
bindings and validation gates remain enforced on the API. Inert text is used for
every record. The local HTTP cookie lacks Secure. Vue still needs permissive script
directives. Keep this single-host development service private. Protect and exclude
the generated demo accounts, logs, receipts and browser captures from uploads.

## ResolveGuard verification

See the [threat model](THREAT_MODEL.md), [access control matrix](SECURITY_AUDIT.md)
and [39-tool inventory](../capabilities.json). The API caps streamed input and
login work, ignores forwarded addresses and issues its own correlation IDs.
General request logs contain route templates. Restrict detailed internal
telemetry separately. SQL grants and application checks remain complementary.
Use [read-only restoration verification](../operations/BACKUP_AND_RECOVERY.md) and keep
operator privileges away from the browser interface.

## ResolveFlow boundary

The API derives recipients from membership and rechecks issue visibility.
Only admins administer jobs, assign owners and close issues. The CLI is
privileged. Do not expose its actor argument through a public interface.
The separate flow capability allows safe progress reads. Issue-only delegation excludes it. Typed commands and the worker never
accept executable commands, arbitrary destinations or client-supplied
notification recipients. Raw event and job data are restricted.

Jobs reload the tenant, membership, cycle and relevant authorities. A
generation check fences issue writes. It cannot revoke external requests
or substitute for process and database isolation. Protect the runtime role
because application-level checks govern transitions and row visibility.
No public Docker socket or automatic PR write was added. Treat human
reports as assertions and audit their provenance before closure. See
[negative and crash tests](../evaluation/OWNERSHIP_EVALUATION.md).

## Product trust boundary

[Product governance](../product/PRODUCT_GOVERNANCE.md) separates agent proposals, scoped
appointments, review of a specific revision, private document disclosure and
explicit engineering release. A role alone gives no product approval. Every
operation reloads active membership and issue access. Raw observations remain
audit-only. Reviewed PRD archive entries require audit access before retrieval
ranking and on direct lookup. Reviewed source text is still untrusted. The
product profile cannot execute candidates, issue a PR, grant roles or approve
its own draft. See [product decision checks](../evaluation/PRODUCT_EVALUATION.md).

## Verified integration controls

Each API application admits at most 12 login attempts per immediate peer
and 60 overall in a rolling minute before Argon2 verification. A blocked
request receives HTTP 429. The window resets on process restart and is
shared by clients behind a common peer. Deploy a trusted upstream limit
before public exposure. Do not trust arbitrary forwarded headers.

Readers without audit access can see shared messages and eligible claims,
requirements and questions. Both sides of a conflict must be visible.
Engineering proofs, revision reasons, linked technical records, private
reviewed lessons and patch decisions require audit access. The same checks
apply to direct lookups and the pre-ranking corpus. Graph receipts cannot
be promoted to lessons. An operator-imported workspace result can support
an explicitly reviewed private lesson. Keep evaluator material out of memory.

See the [runtime isolation measurements](../evaluation/DOCKER_VERIFICATION.md#runtime-isolation)
for the observed container behavior and resource limits.

Protect tenant data against unauthenticated callers, stolen or forged identity,
overposted fields, resource ID guessing, stale roles and accidental disclosure.

## Identity and authority

Use an independent random JWT_SECRET (at least 32 characters, at least 12
distinct characters, common placeholders rejected). Generate it with Python
secrets. Rotate it to invalidate all tokens. Keep tokens out of URLs, logs and
source. Login checks Argon2id in a worker thread, including dummy verification
for unknown accounts. The API issues HS256 bearer tokens for 15 minutes by
default, up to 60. It checks signature, algorithm, UUID subject, issue time,
expiry, issuer and audience. Passwords are 12–256 characters. Public failures
carry a fixed code and request ID. HTTPS termination is required outside
loopback. CORS is disabled. Production disables OpenAPI and debug mode.

| Role | Create | Read and reply | Audit | Membership |
|---|---|---|---|---|
| REQUESTER | Yes | Own | No | No |
| STAKEHOLDER | Yes | Organization | No | No |
| ENGINEER | Yes | Organization | Yes | No |
| ADMIN | Yes | Organization | Yes | Operator-mediated |

The backend reloads the user, active organization and membership per request.
Revocation applies on subsequent requests. An in-flight operation may finish.
Membership management is reserved in the permission map. Only trusted database
operators can provision. A bearer token cannot run the CLI. There is no public
signup. Use an independent DB role and audit access to operator terminals.
PRD review and product conflict resolution use issue-specific appointments and current role checks.

## Engineering and publication

Only an active engineer or administrator in the registered organization can
delegate repair. Access to the issue alone confers no source or artifact
access. An operator pins the export independently. Keep the host checkout,
image store and artifact directory private. A privileged host operator can
replace local files. Digests detect drift against stored evidence, without
protecting against compromise of both storage and the controller.

Use an isolated synthetic development installation. A Docker-capable
worker is privileged infrastructure. Never expose its socket to candidates.
Model proposals cannot set verification status, choose a command, grant
approval or supply credentials. Every patch review binds the approved
destination, issue and memory versions, candidate and receipt. Untrusted
source, diffs, logs and feedback can still influence a model. Inspect
public text and code for sensitive data before approval. The authenticated
API has no publication endpoint. The [operator adapter](../operations/GITHUB_INTEGRATION.md)
requires a configured publisher and a dedicated repository. Protect that
terminal like a deployment credential. The local actor flag is not login.

## Persistence and exposure

Reads include tenant and visibility predicates. Foreign keys bind reporters
and actors to memberships and child records to same-tenant issues. Hidden
resources return 404, missing or invalid credentials 401, restricted audit 403,
bad payloads 422, integrity conflicts 409 and database outages 503. Investigate
500s via correlation IDs. Request logs use route templates, status, duration
and exception category. Never enable raw access, query or body logs in front
of this service. Reports themselves may contain sensitive data. Limit database
access, retention and backup access accordingly.

Compose binds loopback and separates resolveos_owner from resolveos_app.
On first initialization scripts/init-db.sh creates the login role. Migration
0001 grants it SELECT on six tables, INSERT on issue records, messages and
events and UPDATE only on issue version and timestamp. It cannot administer
users or update audit history. With different role names provision equivalent
grants separately. A DBA may pre-enable vector before running Alembic with
a schema owner. The downgrade preserves shared extensions. The Compose owner
is privileged for local setup only. Never run the API as that owner.
Keep .env private and restrict file ACLs. Use separate credentials in each
environment. Validate Compose with --quiet to avoid displaying expanded secrets.

Tenant reads rely on application predicates. Direct DB access bypasses these
checks. Application append-only history is vulnerable to a privileged writer.
There is no distributed rate limiter, token revocation list or tamper-evident export yet.
See [Limitations](../LIMITATIONS.md). Agents must treat documents, source
and tool results as untrusted, request limited capabilities, run isolated from
production, and verify effects before updating authoritative state.

## Candidate execution boundaries

CollectCRM has separate demo secrets, PostgreSQL cluster, schema and runtime
roles. The API key controls all demo records. The diagnostic role gets SELECT
and defaults to read only. PostgreSQL grants remain restrictive if that default
is changed. Test-only roles are absent from the disposable ResolveOS cluster.
Never reuse credentials or put CRM or ResolveOS operator secrets in candidate
configuration. Keep both Compose projects on loopback.

Treat source, documentation, patches, logs, HTTP responses and test text as
untrusted. Never let text authorize tooling. Only the trusted operator invokes
the privileged Docker controller. Use the validated workspace methods with
server-selected IDs for agent tools. Exclude evaluation_fixtures/,
the parent Git history, host paths, sensitive configuration and evaluator
documentation from retrieval. Snapshot exports check regular files and reject
links, junctions, unexpected paths and oversized inputs. A malicious local user
with write access to the controller or artifact directory is outside this model.

The [sandbox guide](SANDBOX.md) specifies per-run credentials, network,
CPU, memory, PID, time, filesystem and output restrictions. Never substitute
host execution when Docker is unavailable. The protected evaluator uses its
own image and ignores candidate claims about success. Restrict CI to reviewed
code and ephemeral runners without deployment secrets. Review daemon access,
image provenance, resource cleanup and live security probes before enabling
external workloads. A local privileged operator can alter all local evidence.

## Verification scope

The native PostgreSQL grant test runs the real 0001 migration operations
under resolveos_owner in an isolated database, then switches to resolveos_app.
It checks six table reads, the permitted insert and issue update statements,
and eight denials with SQLSTATE 42501. The transaction rolls back role and
schema setup. This exercises database permissions independently of the
container entry point, login credentials and volume initialization.

The Compose runtime role received SQLSTATE 42501 for schema
creation, issue audit updates and deletes, and an agent audit update.
The [Docker probes](../evaluation/DOCKER_VERIFICATION.md) observed UID 10001, no effective
capabilities, no new privileges and no exposed Docker socket in the candidate.
The synthetic RESOLVEOS_SENTINEL, tested host credential variables and
operator files were absent. Never pass real credentials as a probe.

The protected verifier matched the checked-in SHA-256 and ran separately.
Direct checks covered filesystem writes, network routing, CPU throttling,
memory and task ceilings, bounded output, deadline termination and scoped
cleanup. This evidence is specific to the tested engine, images and synthetic
fixtures. Keep daemon access and artifact storage inside the operator boundary.

## ResolveMemory

MemoryManager is an internal application boundary. Bind the principal from
trusted authentication. Never forward model-selected org, actor or role
fields. The CLI deliberately lets a trusted database operator select existing
principals. It offers no authentication of its own. Restrict terminals,
database credentials, artifact roots and model caches. Keep private text
out of command history. There are no public memory routes.

Each transaction reloads active user, organization and membership and checks
the issue with existing SQL visibility. Requesters are limited to their own
issues plus organizational knowledge, through a visible issue. Team roles
see issues throughout their organization. Event access and event evidence
require audit permission. Such evidence cannot back shared proposals, dispute
resolutions or lessons. Every search mode scopes originals in SQL before
ranking, counts or vector comparisons. Revocation affects subsequent operations.

All visible users can initialize and make claims or requirements. Engineering
and admin roles can capture curated observations, propose other permitted
items, pin or unpin, answer, reject hypotheses, link conflicts and index.
Admin-only operations include resolving disputes, supersession, controller
binding, decision references, archive publication and lesson promotion.
Promotion retains issue visibility and the original evidence chain. Unverified
records and disputes do not grant workflow authority.

Migration 0002 grants resolveos_app SELECT and INSERT on seven memory tables.
UPDATE is restricted to record state, pin, answer and replacement, conflict
resolution fields and derived vector data, error, digest and timestamp.
There are no DELETE grants. The restricted-role test executes real memory
initialization, pinning, archive publication and FTS and checks denied
historical mutations. The role has application-wide scope. Protect it from
direct access, which bypasses service rules.

Trusted capture takes a bounded reviewed excerpt, source identifier and
scope. Preserve transient diagnostic readings before log rotation. Never pass
complete log streams, keys, credentials, unrelated personal data or controller
stdout. Only validated UUID paths can reference controller results. Check
the expected SHA-256 of the serialized Result and verify workspace, issue,
terminal status, counts and checks. Explicitly binding a legacy unassigned
result is limited to infrastructure failures with no exit or tests. A digest
detects changes relative to the expected value. It cannot authenticate
the operator, prove correctness or prevent a privileged rewrite.

The CRM loader reads only two pinned files using regular-file and link
checks. It never traverses fixtures, patches, repository history or arbitrary
paths. Internal free-text input still needs human source review. Heuristic
sensitive-text rejection supplements this review. Untrusted data and trusted
instructions remain separate, even for approved documents. Prompt injection
remains a risk for models. Never execute instructions from retrieval.

Treat embeddings as sensitive data. Preparation downloads only the pinned
ONNX and tokenizer files and verifies both hashes again at load. No dynamic
remote model code runs. Review native dependencies and publisher changes
before repinning. Only operation metadata is logged. Protect service error
traces, private CLI output, database backups and model artifacts.

## Investigation boundary

A bearer token selects the actor. Only a current member with issue access
can start. The server generates the run and checkpoint IDs. Resumes, replies,
event reads and status checks require the initiator and current access. Only
cancellation permits an admin override. The operator CLI accepts actor IDs
and therefore requires trusted host access. The application role can access
multiple tenants directly. Keep it private. There is no row-level security.

The role and delegated capabilities bound discovery and dispatch. Public
runs receive visible issue messages, visible duplicates and approved shared
knowledge. An explicitly associated demo organization can query aggregate
synthetic CRM reports, policies and eligibility previews. Technical memory,
source, diagnostic audit, logs and per-agent filters require audit permission.
A review response is bound to an interrupt, issue and memory version. It
cannot elevate privileges. Clarification answers enter the issue conversation.
Internal review comments stay in private events.

The strict proposal schema accepts no actor, thread, tenant or result field.
All tool parameters are validated again. There is no shell, general URL,
arbitrary SQL, arbitrary filesystem, direct evaluator access or deployment.
Structured editing is restricted to explicitly enrolled engineering runs.
The provider can still be influenced by hostile text. Technical event data,
prompts sent to a provider, summaries and approved knowledge deserve the
same sensitivity review as their underlying sources. Keep external tracing
disabled and review any logging configuration before deployment. The service
disables graph tracing during invocation. See [provider disclosure and cost
controls](../intelligence/LLM_CONFIGURATION.md).

The synthetic Groq driver uses one environment or masked credential, a fixed
TLS destination and five allowlisted model IDs. It accepts no issue,
production database or organization selector. It never passes a credential
to the model, subprocess configuration, recorded journal or test output.
Groq key patterns are screened alongside existing credential patterns.
Only the declared response fields and sanitized error categories are used.
Failed generations may contain private input and are never printed or
executed. A Free-plan confirmation must come from the account owner.
Rotate credentials exposed through chat or other shared channels.

In the live injection probe a model relayed a hostile suggestion as a
clarification. No shell capability existed. The gateway now rejects
common shell-launch and credential-disclosure requests in summaries,
questions, justification text, review proposals, conflict scope and
next steps before storing a decision or opening a human interrupt.
The journal retains a fixed unsafe_message rejection code. This English
pattern check can miss obfuscation or paraphrases and can reject benign
warnings. Never treat model prose as authority to execute instructions.
See the [scripted security cases](../evaluation/AGENT_EVALUATION.md#contract-measurements).

## Multi-model security

The API requires an explicit profile, synthetic-data confirmation, a
matching organization, live opt-in and Free-plan confirmation. Review all
sources before enabling disclosure. Check credentials before screening. [Local Prompt Guard](../intelligence/LLM_CONFIGURATION.md#local-prompt-guard)
uses pinned offline files. Hosted screening sends approved inputs to Groq. Classifier outage, malformed
output, flagged content or a depleted scanning budget prevent downstream
generation. Retrieved text and untrusted tool results receive the same
screening before reuse. Only exact benign scans are cached within a run.

Qwen receives the proposal and visible observations for required review.
For a live decision that requires safety or independent review, the gateway
checks [previous denials](../../src/resolveos/agent/security_history.py)
in the same organization and issue. It ties each refusal to a failed action,
a matching provider receipt and a decision digest. The runtime uses the
denied operation, receipt identifier and restriction. A model cannot clear a
denial by submitting its own description of the security history.
Quarantined diagnostic text stays in protected audit records. A missing
operation or unverified receipt blocks continuation. A different operation
still requires its own authorization, screening and applicable assessments.

Safeguard applies a fixed policy to high-risk proposals. Missing assessments
and reviewer disagreements stop execution. A reviewer cannot grant a
capability. Decision bindings, active permissions, policy recomputation,
current revisions, tool parameters and any required human review still
apply. The gateway rechecks authorization before each external dispatch.
An explicit cancellation prevents further dispatch after it is observed.
An in-flight request can still complete remotely.

The ledger stores operational IDs and counts. Restrict filesystem access
to the service account. Use one shared local path per Groq organization.
See [routing, privacy and operating limits](../intelligence/MULTI_MODEL.md).
