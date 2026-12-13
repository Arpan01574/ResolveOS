# Product governance

[Documentation](../README.md) · [Workflows](REQUIREMENTS.md)

[Follow-up and delivery](ISSUE_LIFECYCLE.md) retain the original mandate.
A reminder is advisory. The exact PRD requires a current human decision and
a separate authorized ticket release. Changed scope requires reconciliation.
A completion declaration cannot establish business impact. Unmeasured
outcomes remain outstanding.

The unit of authority is an authenticated member acting on one visible issue in
one organization. The API derives identity from the bearer token and reloads
membership. Trusted CLI operators supply identity explicitly and must protect
database access. Neither issue text nor tool arguments can assign a role.

| Actor | Permitted action |
| --- | --- |
| Requester | Create an issue, see their permitted progress, reply to clarification and provide feedback |
| Stakeholder | Participate through messages. Review a disclosed revision and resolve product conflicts only when appointed |
| Engineer | Start and operate product runs, inspect private evidence, confirm a safe disclosure and issue a reviewed ticket plan |
| Admin | Same operational access, appoint or revoke one reviewer, explicitly archive an approved snapshot |
| Assigned stakeholder or admin | Decide conflicts and answer a bound PRD interrupt while the appointment is current |
| Model | Select registered operations, propose edits, ask for review and propose a decomposition. No reviewer assignment, decision, disclosure, ticket release or implementation capability |

## Stakeholder disagreements

A position attaches a human message ID to a requirement, feature, population,
operation, condition, attribute and value. ResolveMemory derives the author from
the original message. Equal normalized scope and attribute with differing values
register a contradiction. The planner may flag an ambiguous pair by position ID.
A duplicate pair reuses the existing conflict. Different populations alone do
not imply contradiction. The model cannot grant authority to a stakeholder group
named in a discovery section.

All open disputes block review. The appointed reviewer selects an existing
position and supplies a reason and replacement requirement. Its sources must
include the selected statement and exclude the losing one. The operation records
the disputed memory item, authenticated selection and new revision atomically.
Earlier texts, source references, decisions and their dates remain available.
Access decisions bind the structured requirement scope. A subsequent conflicting
edit cannot silently remove that selection. A new compromise needs fresh input and
review. Arbitrary negotiated outcomes and authority chains are outside this MVP.
Handle unrelated memory disputes through the existing memory approval controls.

## Approval and disclosure

PRD content is private until explicitly reviewed for disclosure. An engineer or
admin must read all fields, including the original text and linked statements,
and confirm the exact digest before an assigned stakeholder can see that
revision. The clearance is bound to the appointment. A new revision or appointment
needs fresh clearance. An assigned admin already has audit access. Raw action
data, source excerpts, journal, ticket plans and private archive remain restricted.
The display layer must render untrusted fields as text. Human clearance can miss
sensitive prose. Never approve raw private excerpts for business display.

The graph pauses for PRD review only when deterministic checks pass. An appointed
reviewer must differ from the run owner. Inspect the approval packet, actual
document, comparison and supporting evidence. Approval explicitly covers the
objective, solution, constraints, scope, prospective targets and any deferred
measurement plan. A PRD interrupt binds the run, action, mandate, revision UUID
and digest, issue version and memory version. A response needs the exact binding,
a reason and one of APPROVE, REJECT, REQUEST_CHANGES or REQUEST_INFORMATION.
The generic journal maps negative outcomes to DENY. The immutable product
decision preserves the exact choice. Other approval categories do not count.

Changing authority, cancelled interrupts, stale input, expired source policy,
new conflicts or a changed revision prevent inappropriate approval. Replay of
an identical recorded response is harmless. Cancellation and rejection cannot
be turned into approval by retry. Each changed revision needs another review.
The decision at the previous approved head is linked from the new revision.
The backend checks current mandate and membership again at plan and release time.

## Engineering release

A proposal names the approved revision number and digest. Each keyed work item
includes title, category, scope, non-goals, priority, requirement-to-criterion
coverage, verification method and prerequisite keys. Objective references come
from the approved requirements. Unknown, excluded, self, duplicate and cyclic
dependencies or coverage errors block persistence. Mandatory criteria must all
be covered. A human engineer or admin confirms the exact plan digest, checks
semantic scope and reconciles the IDs of the prior ticket batch explicitly.

The issue lock serializes writes. A single transaction inserts OPEN tickets,
dependency edges, a memory journal entry and progress events. Releasing the same
approved plan returns existing IDs. A competing plan for that revision fails.
An explicitly reconciled later batch preserves historical tickets without changing
their status. Assignment, external work creation, completion and issue closure are
outside the release path. A ticket title cannot confer delivery authority.

## Assurance boundary

Structured checks constrain references and selected operations. They cannot
establish the truth of prose, infer every contradiction, validate business ROI
or guarantee the relevance of retrieved passages. Data expansion and detected
policy-bypass proposals fail closed. Pattern checks are conservative and imperfect.
Human review is essential. No data export permission is granted by this workflow.
Read [security](../security/SECURITY.md) and [results](../evaluation/PRODUCT_EVALUATION.md) before use.
