# ResolveCore architecture

[Documentation](../README.md) · [Architecture](../README.md#architecture)

[ResolveProduct](PRODUCT_ARCHITECTURE.md) reuses this graph, checkpoint store,
decision envelope, journal, registry, scoped memory and metered provider. Its
four tools operate on product data. A PRD interrupt has a separate human
decision record. Generic review choices never authorize a PRD or ticket.

The [decision contracts](../evaluation/AGENT_EVALUATION.md) show which proposals the backend accepts. The [live investigation](../FINAL_EVALUATION.md#accepted-dashboard-decision) illustrates where a model can still fail.

```mermaid
flowchart TD
  A[Authenticated API or trusted operator] --> B[Current membership and issue access]
  B --> C[Runtime and LangGraph cursor]
  C <--> D[(resolve_graph checkpoints)]
  C --> E[Planner and budget reservation]
  M[ResolveMemory] --> E
  E --> F[Provider gateway]
  F -. Groq Free .-> R[Screen and route within model quotas]
  R --> V[Conditional independent review and safety check]
  V --> G
  F --> G[Typed decision and evidence checks]
  G --> H[ResolveGuard capability check]
  H --> I[Named CRM diagnostics]
  H --> J[Approved source snapshot]
  H --> M
  G --> K[Plan, classification, reflection or handoff]
  G --> L[Persistent question or review]
  L --> B
  I --> N[(Action and event journal)]
  J --> N
  M --> N
  K --> N
  N --> C
```

## Who decides what

One Runtime owns a bounded investigation segment. The planner assembles the original report, recent messages and answers, the current plan and disposition, prior action IDs and observations, remaining resources, available tool schemas and authorized memory blocks. System instructions are versioned separately. Only the registered provider proposes domain actions. No title, test label or expected outcome selects a path. A model may replace a short plan after an observation or act directly. An update replaces the projection while earlier plans remain in ordered events.

A ReAct-style iteration accepts one structured proposal. The executor validates the proposal, current authority, source revisions, references, repeated attempts and budget before dispatch. Tool arguments are JSON text validated against the named schema. The backend supplies tenant, actor, issue, endpoints and actual observations. No model-supplied outcome can mark an action successful. A summary is an untrusted proposal. No hidden reasoning or complete prompt is journaled.

## Registry and authority

Deployment defaults to disabled. The existing OpenAI adapter is unchanged.
The [Groq Free profile](../intelligence/MULTI_MODEL.md) supports authorized synthetic
organizations and disposable evaluation. Both use the same typed decision.
Groq receives an equivalent inline schema with literal values expressed
as single-value enums. The planner constrains citations to successful recent
tool actions. The executor independently checks journal ownership and status.
Memory proof identifiers are labelled separately in provider context.

Authorized tools share argument definitions by schema name. The backend
still validates the full types. Identical objectives, messages and memory
blocks can reference earlier text through same_as while retaining source
identity. A linked human reply is paired with its question. A repeated
question in the visible conversation can trigger a request to review
the subsequent reply. This check cannot determine whether an answer
fully resolves the underlying ambiguity.

Every operation requires an active account, organization membership and issue access. Requesters see their own issues. Stakeholders, engineers and admins have team visibility. Delegation only narrows current grants. The API exposes no authority overrides. Internal tools require engineer or admin audit permission. CRM tools also require an exact configured demo organization. All 25 registered names were exercised in local integration tests or the scenario harness. Each tool is version 1, has an eight-second ceiling and returns a screened observation capped at 4,800 serialized bytes. Oversize output is flagged as an excerpt. A tool can fail before dispatch, including on bad arguments or missing authority.

| Tools | Purpose | Authority and risk | Result |
|---|---|---|---|
| `issue`, `conversation` | Current classification, report and messages | Visible issue, low read | Source IDs, actor and scoped text |
| `duplicates` | Accessible related reports | Visible issues, low read | Up to five candidates with match signals |
| `archive` | Active knowledge and policy search | Low read, public lane limited to organizational knowledge | Chunk and revision IDs, date and approval |
| `dashboard`, `breakdown`, `productivity` | Synthetic reports with date windows | CRM, low read, individual agent filters require technical access | Validated HTTP observations and evidence IDs |
| `policies`, `eligibility` | Fetch the register and preview a timestamp | CRM, low read | Approved versions and observed decision, no call initiation |
| `logs`, `audit` | Correlated logs and independent status totals | CRM and internal, restricted read | Filtered events or parameterized read-only SQL, evidence IDs |
| `repo_files`, `repo_search`, `repo_read`, `repo_metadata` | Inspect allowlisted CollectCRM files and baseline digest | Engineering, internal read | Fresh bounded snapshot, no caller path outside the export |
| `core`, `recall`, `page`, `evidence` | Working state, ranked history, original source and proof | Internal memory read | Scoped records with provenance |
| `questions`, `conflicts`, `rejected`, `classification_history` | Recover answers, open disputes, rejected hypotheses and the current actor's recent proposals | Internal memory read | IDs, statements or decision history |
| `note`, `reject` | Propose findings or reject a hypothesis with a proof ID | Internal memory write | Attributed change and action journal |

Every dispatched result is tied to an action ID and timestamp. CRM captures also retain scope, request ID and HTTP status where applicable, the normalized digest and a bounded evidence excerpt from ResolveMemory. The internal event view can include technical snippets. The initiating actor alone reads the run and must retain the required rights. No technical transcript is forwarded to a requester. A review grants no additional privilege. Source text, logs, past responses and retrieved content cannot authorize new capabilities. See [security](../security/SECURITY.md).

## Memory and clarification

ResolveMemory keeps its original records and authority model. Each technical segment attempts one batch of up to 128 missing source vectors before planning. The source identity, model and content digest determine pending work. An INDEX_BATCH event records indexed count, failures, error and backlog. The operator can retry eight batches per invocation. Message persistence is independent of local ONNX availability.

A tool may request exact, lexical, semantic or hybrid retrieval. Automatic routing starts with IDs, symbols, natural language or mixed terms respectively. Weak or ambiguous results can trigger one complementary mode unless memory already corrected the lookup. The model can fetch a source by ID. Corpus filters determine access and policy validity before ranking. Duplicates use a distinct scoped search over other initial reports. Similarity depends on available vectors and cannot prove identity.

ASK_USER includes an ambiguity type, a stable key, a reason and a human-only assertion. The prompt asks the model to examine known answers and available diagnostics first. Backend checks reject a false assertion, repeated normalized questions and previously answered keys. Partial answers permit narrower follow-ups. Related semantic hits are hints. They do not establish information sufficiency. A clarification stores a question and links an actual human message as evidence. Reviews stay in private events. A conflict proposal must cite original conversation message IDs. Contradictions or unclear relationships preserve both attributed claims and request review. Scope, time and complementary relationships can be recorded without declaring a dispute.

## Conclusions and recovery

Labels are UNKNOWN, BUG, ENHANCEMENT, NEW_FEATURE, CONFIGURATION_OR_OPERATIONAL and DUPLICATE. A proposal includes uncertainty, an alternative, missing information and contradictory references. Prior and new labels are journaled. Only evidence-supported classifications with write authority can change the issue projection. Status stays NEW. Duplicate candidates always require review and never merge automatically.

* A calling disposition needs the effective approved OUTBOUND register and an actual preview. The backend evaluates the local opening interval and checks policy identity, version, instant and timezone. A mismatch and an intentional restriction have distinct dispositions.
* A supported report discrepancy needs comparable filters, a dashboard total, an audit or status breakdown and the still-effective reviewed operating handbook. The gate extracts the collection basis and compares count and amount. This narrow gate cannot verify arbitrary reports or prove a root cause.
* Other supported investigation labels need original issue or conversation evidence. Reference integrity and source type alone cannot establish semantic correctness. Conflicting references or UNKNOWN block a definitive claim.
* REFLECT links a recorded failure or rejected hypothesis to an unverified lesson and an alternative. The model may retry a transient operation or change approach. Denials, unknown model outcomes, repeated stalls and exhausted budgets have deterministic stops. Infrastructure errors supply no passing or failing test verdict.

For reconciliations and policy comparisons, the classification projection
separates observations used by the gate from other cited context. The
action journal preserves every model-proposed citation. Measure raw proposal
relevance and gate-selected evidence separately.

See the [execution guide](../engineering/AGENT_EXECUTION.md) and [provider settings](../intelligence/LLM_CONFIGURATION.md). [ResolveEngine](ENGINEERING_ARCHITECTURE.md) adds explicitly delegated repair operations to this graph. Deployment, merging, product approval and issue closure remain outside its authority.
