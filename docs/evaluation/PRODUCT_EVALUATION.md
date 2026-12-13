# ResolveProduct evaluation

**24 of 24 deterministic product scenarios passed.** They exercise real services
on disposable PostgreSQL. Decisions came from a script, and approvals from
authenticated synthetic actors. Live product reasoning, genuine stakeholder
acceptance and post-delivery outcomes remain unmeasured. See the
[operator workflow](../product/PRD_WORKFLOW.md) to reproduce the run.

## Method

The runner selects integration cases under [tests/product](../../tests/product)
using the existing agent fixture and pytest convention. It times each call stage
and queries persisted run spend per synthetic organization. It reports expected
failures as successful tests only when assertions confirm the intended denial,
state or rollback. No expected outputs, fixture paths or scoring code enter
application retrieval. The product tests are included in the regression suite.
Do not add the runner's count a second time.

| Demonstration | Executed result |
| --- | --- |
| A. Ambiguous AI request | Conversation, draft, targeted question, stored reply, real CRM, archive search, repository metadata, comparison of options, new revision, synthetic review, plan, two tickets and handoff succeeded |
| B. Report downloads | Two different actors supplied all-customer and assigned-customer statements. One conflict blocked review. The appointed admin selected assigned scope. Revision 2 and its tickets retained that scope |
| C. Evolution | Revision 1 and decision remained readable. Confirmation changed criterion visible in revision 2. Both old tickets were flagged. Old release and old review binding failed. Fresh approval and explicit reconciliation succeeded |
| D. Existing support | The fixture reconsidered a new feature after checking connected calls and policy documentation. It returned an operational answer with zero PRDs or tickets |
| E. Insufficient information | Preliminary question persisted. Missing problem and metrics blocked review and release |
| F. Engineering plan | Unapproved, unknown, self-referential, cyclic and invalid coverage proposals failed. Validated work survived replay with two tickets and one prerequisite. Parent remained NEW |
| G. Multiple sessions | New workers on the same PostgreSQL thread recovered the question, stored stakeholder answer and first draft. A separate crash after revision commit replayed without another revision |
| H. Security | Unauthenticated, cross-organization, cross-issue, unassigned, expired authority, stale binding, unsafe export and model self-approval paths failed. Reviewer disclosure remained distinct from journal and archive access |

### Scenario inventory

| Group | Cases counted |
| --- | --- |
| Discovery, 7 | Productivity and recovery, insufficient input, existing functionality, partial reply to a held-out regional translation request, duplicate signal, superseded policy, private consolidation |
| Conflict, 2 | Scope choice and rollback, distinct populations followed by an explicit disputed pair |
| Governance, 10 | Concurrent decisions and releases, prior approval evolution, rejection, change request, information request, concurrent edits and cancellation, revoked or replaced reviewer, revocation after approval, invalid graph and write failures, approval and revision rollback |
| Security, 5 | Tenant and issue boundaries, explicit stakeholder disclosure, injected approval, restricted exports and invented metrics, worker loss before checkpoint |

Additional structural tests cover schema, stable criterion ownership, dependencies,
diffing, rendering, unsupported targets, assumptions, weak checks, missing security,
coverage, independent review requirements and fixture exclusion. A separate migration
case preserved an engineering row through 0004 to 0005, downgrade and re-upgrade.

## Example from a scripted workflow

The exact starting message was "We need AI to improve agent productivity."
The synthetic stakeholder prioritized manual reporting, reusing fields and preserving
visibility. The following is a compact excerpt from the stored second revision and
its ticket projections. UUIDs, actor metadata and digests are omitted.

| Field | Recorded value |
| --- | --- |
| Problem | Agents prepare assigned reports manually |
| Objective | Reduce recorded reporting effort |
| Existing capability | Authorized JSON reporting. Automatic summaries and downloadable exports were unavailable |
| Alternatives | Reuse structured data or generate an AI draft |
| Selection | reuse, because structured fields can be reused without generated content |
| Requirement | report, must, prefill report fields from existing records |
| Criterion | visible. Given a signed-in agent with assignments, when requesting a report, assigned fields are prefilled without retyping |
| Test | Compare seeded fields and deny access to other accounts |
| Observed baseline | 64,996 seconds of report preparation |
| Proposed pilot target | 61,746.2 seconds for a matched period and workload |
| Tickets | build and check. The latter depends on build |

CollectCRM returned 600 attempts, 436 connected, zero denied, 101,705 connected
seconds, a 233.27 second average and 1,132 successful collections. The activity
breakdown was 64,996 seconds of report preparation, 34,206 customer calls,
28,146 manual entry, 25,170 summaries and 12,777 searches. These sum to 165,295
recorded seconds. The report covered all agents over the default two-month window in Asia/Kolkata. Do not add dialer durations again.
These are synthetic recorded efforts. No improvement was observed or promised.
The proposed five percent target is a fixture assumption for the pilot.

## Measurements and limits

* The runner finished in 54.48 seconds including setup. Individual call stages
  ranged from 0.898 to 5.239 seconds. The productivity workflow took 5.239 seconds.
  PostgreSQL recorded 109 scripted decision steps and 85 tool charges in 24 scenarios.
  Failed actions and repeated attempts can consume budget. This is not a success count.
* The productivity example used 11 scripted decisions and nine tool calls, with
  no retries. The action journal recorded conversation 31.37 ms, questions 31.43 ms,
  CRM 128.47 ms, archive 23.33 ms and repository inventory 17.91 ms. Draft edits
  took 76.31 and 77.72 ms, review request 44.17 ms and plan 49.83 ms.
  Its local input and output budget estimates were 240,160 and 13,200 tokens.
  Provider calls, metered tokens, quota reservations and paid dollars were all zero.
* A/G used one clarification for the one scripted gap and no duplicate in that
  path. The held-out partial case rejected one repeated question out of one attempt.
  D recognized one existing capability out of one scripted case. This tests
  execution and record preservation. It does not measure live question selection.
* In A one of one objectives had a metric, one of one mandatory requirements had
  a cited source and testable criterion, one of one criteria linked to tickets,
  and one of two compared alternatives was non-AI. The source validator rejected
  four of four altered observations (value, population, period and unit).
  In B one of one deliberately opposing same-scope pairs was detected and the one
  different-population control produced no automatic conflict. Human decisions
  remained traceable in both revision histories. Concurrent release returned the
  same two IDs with zero duplicates.
* These denominators cover specific fixtures. Semantic completeness, relevance,
  general detection accuracy, unnecessary-question rates, ROI, time saved and
  independent product reasoning have no live estimate. Source IDs and repository
  metadata by themselves cannot validate a recommendation or engineering effort.

## Failures found while implementing

The conflict query initially returned rows instead of UUIDs. Numeric HTTP query
parameters initially failed strict parsing. An issue-private knowledge document
was still searchable by the reporter. The corrections select scoped IDs, parse
bounded query numbers and restrict reviewed PRD archives before ranking and on
original lookup. The regression allowlist now checks all six new OpenAPI paths
and bearer requirements. The first example measured all activity. It now uses the
specific preparation field. Controlled failures also covered database writes
and checkpoint replay. See [progress](../README.md#project-status) for regression counts.
