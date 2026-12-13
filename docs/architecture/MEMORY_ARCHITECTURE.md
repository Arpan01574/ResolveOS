# ResolveMemory

[Documentation](../README.md) · [Architecture](../README.md#architecture)

[Resolution history](../product/ISSUE_LIFECYCLE.md) adds a private candidate after
confirmed closure. The closure references the target, delivery and request.
An administrator may explicitly review it into the existing archive. A
reopening disputes the candidate and excludes its document from current
search while preserving authorized history and provenance. Scheduler
metadata and reminders do not advance the memory journal.

Issue memory is a working interpretation. A version in the memory journal cannot
advance an issue version, grant membership, authenticate a source, establish a
correct total, change a test result or grant workflow approval. The existing
issue service owns issue writes. The authenticated API exposes scoped knowledge search. ResolveCore accesses memory through registered operations.

```mermaid
flowchart TD
    Operator --> Manager[MemoryManager]
    CoreAgent[ResolveCore] -->|validated inputs| Manager
    Manager --> Gate[Store checks identity, membership and issue]
    Gate --> Core[Core records and journal]
    Gate --> Recall[Recall projection]
    Gate --> Archive[Versioned archive]
    Gate --> Proof[Evidence capture]
    Controller[Trusted controller results] --> Proof
    CRM[Reviewed CRM handbook and proposals] --> Archive
    History[Existing messages and authorized events] --> Recall
    History --> Proof
    Proof --> Recall
    Core --> Recall
    Recall --> Rank[SQL filters + FTS + cosine + RRF]
    Archive --> Rank
    CPU[Local MiniLM] --> Vectors[Derived vectors]
    Vectors --> Rank
    Core --> Budget[Context and eviction]
    Rank --> Budget
    Budget --> Blocks[Untrusted data blocks]
    Core --> Review[Explicit admin review]
    Review --> Archive
```

All three tiers share PostgreSQL. The [retrieval guide](../engineering/RETRIEVAL.md) describes
ranking, model compatibility and indexing. [Security](../security/SECURITY.md) covers the
trust boundary. See [measured scenarios](../evaluation/MEMORY_EVALUATION.md).

## Durable records in revision 0002

| Table | Purpose and key relationships |
|---|---|
| memory_records | Per-issue typed bodies up to 1,200 characters, creator, state, optional subject/attribute/value, evidence, answer, pin and replacement. Includes lessons pending review |
| memory_revisions | Immutable per-issue version, actor, operation, timestamp, reason and affected record, conflict or evidence. Version n follows n−1 |
| memory_conflicts | Unique ordered pair of same-issue records. Resolution fields retain reviewer, reason and supporting evidence. A null resolution means open |
| memory_evidence | Immutable source kind and ID, occurrence and capture times, collector, scope, bounded excerpt, SHA-256 and optional execution outcome |
| knowledge_revisions | Stable key per organization and optional issue. Positive unique version including null scopes, canonical text, digest, category, source, author, approval, validity, predecessor and optional private lesson |
| knowledge_chunks | Tenant and revision FK, order, heading, canonical character offsets [start, stop), byte estimate, text and digest |
| memory_vectors | Disposable projection keyed by tenant, source type, source ID and model identity. Stores issue scope, digest, timestamp and either vector(384) or failure code |

Identity and actor FKs include tenant keys. Private references include the issue.
Polymorphic references are selected from scoped original records in code and
vector joins recheck scope, type, ID, digest and model. The migration adds GIN
indexes for message content, record bodies, evidence and chunks. Scope and
unique indexes support revision order and vector filtering. Downgrading drops
memory and its indexes. Only rehearse this on disposable databases. Existing
messages, audits and the vector extension survive. Keep a backup before upgrades.

## Working set and provenance

```mermaid
sequenceDiagram
    participant Client as Trusted service
    participant M as MemoryManager
    participant DB as PostgreSQL
    Client->>M: initialize or propose with expected version
    M->>DB: BEGIN, reload active principal, lock visible issue
    M->>DB: Read current journal version and check sources
    alt Stale or unauthorized
        M->>DB: ROLLBACK
        M-->>Client: Failure with fixed code
    else Accepted
        M->>DB: Insert record or update projection fields
        M->>DB: Append revision and any structured conflicts
        M->>DB: COMMIT
        M-->>Client: Typed result with stable IDs
    end
    Client->>M: Explicit indexing after commit
    M->>DB: Upsert compatible vectors in retryable batches
```

Initialization is lazy and retryable for existing issues. The first claim links
to the first message through evidence and preserves its author. A long report
has an excerpt and a reference to the complete message. Each mutation runs in
a fresh transaction. A visible issue row lock serializes changes including
initialization and replies. The version check under that lock rejects stale
proposals. Reload and reconsider before retry. Current projections plus the
journal form a persistent checkpoint. There are no model session snapshots.

* Proposed facts, claims, questions and hypotheses start unverified. Rejection,
  explicit replacement and the message answering a question remain traceable.
  A summary needs evidence. A reflection is an attributed interpretation.
* The internal collector records what a reviewed API, diagnostic or log excerpt
  showed, including scope. A verified observation establishes only the reading.
  An operator must check its source. Decision records point to approved
  revisions and remain historical references when validity changes. Validate
  current applicability again with a policy query.
* Different values for the same normalized subject and attribute produce an
  unresolved pair. Operators may also link free text. Both original bodies
  remain available, even after an admin records evidence and disputes one.
  Similarity alone establishes no contradiction.
* Engineers and admins can pin eight records of at most 600 characters each
  per issue, with reasons up to 120 characters. Explicit unpinning is journaled.
  Up to 200 active records and 100 open conflicts fit the working set.
  Excess writes roll back. Review and resolve or supersede obsolete records.
* Propose a Lesson from in-scope evidence. Repeated identical candidates return
  the existing ID. Pending candidates have unverified state. An admin may
  promote once to a private reviewed lesson linked to its candidate, supporting
  evidence and reviewer. Corroborated means reviewed here. Text cannot certify
  an engineering result. Execution lessons include the original outcome.

## Paging, compaction and integration

Construct MemoryManager with Store(session_factory, organization_id, user_id,
issue_id) from authenticated context. Each call checks access again. Trusted
services own evidence capture and curation. Registered tools can reuse the Pydantic
JSON schemas below. Never expose the underlying Store, raw SQL, arbitrary
file input, identity selection or unrestricted operator methods to a model.

| Input | Facade method and output | Boundary |
|---|---|---|
| Bound scope | core.read → Core with records and open disputes | Visible issue |
| Page | core.history → up to 50 changes | Visible issue |
| Proposal | core.propose → Item | Only claims and requirements for non-engineers without admin rights. No verification fields |
| Query | search → Results including provenance, quality, conflict IDs and diagnostics | Scoped recall, archive or both. Audit permission for events |
| PageRequest.refs | page → Hit list | Up to 12 authorized IDs, explicitly historical |
| PinRequest | request_pin → Item | Engineer or admin. Require a separate capability before exposing this write |
| Window | context → Context | Visible initialized issue |
| Lesson | propose_lesson → Item | Engineer or admin, pending review |

The context API reserves trusted system, tool, framing, safety and output costs
once. The runtime owns the corresponding trusted instructions. Pass the current
user input in Window.query. Only untrusted blocks enter the result. Default cost
is UTF-8 bytes of each JSON block and a newline, a conservative estimate.
Counter is injectable. LOCAL.count measures the MiniLM tokenizer including
special tokens, which is specific to that encoder. Recount the complete
provider request after serialization.

Current input and issue ID, objective, unresolved pairs and their claims,
constraints, decisions, verified observations, pending questions and pins take
precedence. Their evidence IDs travel with them. Optional explicitly requested
pages precede approved knowledge, focused search and ordinary history. Engineering
and product focus adjust priorities. Compaction keeps whole blocks, removes
duplicate IDs and lower-priority optional items, and reports evictions with
tier, reason, references and estimated savings. Use requested and exclude for
page-in and page-out. A mandatory overflow yields no prompt and reports required
capacity. Pressure starts elevated at 70% and high at 85% by default.
Context construction never deletes originals.

Handle missing or hidden sources (404), restricted actions (403), invalid
contracts, integrity or stale conflicts (409), and transient storage errors
(503) separately. Retry indexing after fixing provider failures. Do not
interpret a degraded search, an ambiguous answer, an open conflict or a
reflection as a successful workflow transition. [ResolveCore](AGENT_ARCHITECTURE.md) supplies provider formatting,
capability checks, untrusted input separation and replay policy.
