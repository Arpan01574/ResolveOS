# Issue lifecycle and evidence

[Documentation](../README.md) · [Workflows](REQUIREMENTS.md)

Migration 0007 adds a database check on state changes. It requires the scoped
case sequence, cycle, active actor, legal terminal transition and matching
issue version. Closure also needs the current linked delivery, successful
validation and reporter response. Application checks for unresolved blockers,
policy, scope and approval continue to apply. The [threat model](../security/THREAT_MODEL.md)
describes the remaining trust in application writers.

Read [architecture](../architecture/OWNERSHIP_ARCHITECTURE.md) for identity and persistence
and [operations](../operations/WORKER_OPERATIONS.md) for a runnable example. The original
issue remains the unit of accountability across multiple runs. A human
decision always records a reason. Work reports carry their own version.

## Issue states and authority

| State | Entry and next steps |
| --- | --- |
| NEW | A visible issue was submitted. Enrollment adds an owner or an unassigned condition. |
| INVESTIGATING | Owner or administrator starts investigation. Tracking can also see an active run or a cleared wait. |
| WAITING_FOR_INPUT | Tracking sees a pending clarification. Only the bound human response service records an answer. |
| AWAITING_APPROVAL | A current review is pending. A mandate change, stale revision or invalid binding can block further work. |
| PROPOSED_RESOLUTION | Owner or administrator records a proposal or operational target. The requester sees that delivery is pending. |
| IN_PROGRESS | A released engineering batch or product target is being tracked. All tickets may be done while delivery remains outstanding. |
| BLOCKED | A material condition needs attention, validation failed or the requester disagreed. Remove its cause or create a fresh target. |
| DELIVERED | Owner or administrator supplied a matching delivery attestation for a specific environment and artifact. |
| VALIDATING | The assessment passed. The original reporter must still respond to this exact request. |
| CLOSED | An administrator submitted closure after all checks passed. Only authorized reopening can exit this state. |
| REOPENED | The original reporter, accountable engineer or administrator disputed closure. A new cycle needs fresh evidence. |
| ESCALATED | Owner or administrator paused automation for a human decision. Investigate to resume or cancel to stop. |
| CANCELLED | Administrator stopped work and cancelled active runs and scheduled work. Terminal. |

The service limits manual transitions to investigate, propose, escalate,
cancel, close and reopen. Ordinary investigate and propose commands cannot
skip an active wait, implementation, delivery or validation. The tracker
derives waits and blockers. Delivery and validation use dedicated commands.
The event projection checks the previous state. A graph handoff does not
satisfy the closure predicate. An owner can escalate as an explicit human
disposition. Escalation stops scheduled work. Inspect outstanding reviews
and reassess deadlines before restarting.

## Tickets and blockers

A released ticket keeps its approved requirements, plan digest and edges.
After enrollment run tracking before the first edit. Pass the displayed
version as `expected`. The issue owner or administrator assigns an active
engineer or administrator. They or the assignee can begin, report progress,
request review and record a reasoned human completion.

```mermaid
stateDiagram-v2
    OPEN --> IN_PROGRESS: assigned and dependencies clear
    IN_PROGRESS --> IN_REVIEW: review
    IN_REVIEW --> IN_PROGRESS: begin again
    IN_REVIEW --> DONE: authorized completion
    DONE --> IN_PROGRESS: owner restarts
    OPEN --> CANCELLED: authorized cancellation
    IN_PROGRESS --> SUPERSEDED: obsolete scope
```

An unresolved blocker overlays the reported ticket state. Starting, advancing
or completing work checks live same-plan prerequisites and manual holds.
A dependency clears when the prerequisite is done. Its history remains and
the responsible person can receive a clearance notice. Reopening a prerequisite
blocks dependent work again. The prior completion report remains in history.
Supersession and cancellation need owner or administrator authority. Changed
scope marks the old batch for reconciliation. The existing explicit release
must account for every prior ticket. A new batch never inherits old completion.

## Evidence and closure

1. Define the problem against the original message and current issue version.
   State expected behavior, prior observation, users, scope, policy when
   relevant and rationale. Corrections create a new target number.
2. Bind the environment and artifact digest to an authorized delivery
   attestation. Submit its event ID with the identical target, environment
   and digest. A delivery is a human report. The service cannot inspect a
   production deployment.
3. Record separate evidence for each check and metric after delivery. The
   validator supplies the method, outcome and evidence ID. Incomplete,
   blocked, failed or unexecuted checks prevent success. A failed assessment
   is immutable. A corrected attempt starts a fresh target.
4. A successful assessment creates a validation request. The original
   reporter responds with its ID and delivery binding. RESOLVED permits
   further review. PARTIALLY_RESOLVED, NOT_RESOLVED, UNABLE_TO_VALIDATE and
   MORE_INFORMATION all prevent closure. A message or silence has no effect.
5. Inspect `validation` for structured blocking reasons. An administrator
   must explicitly close. The service checks current owner, evidence, scope,
   verification, responder, unresolved conflicts, jobs requiring attention,
   active runs and blockers again under the issue lock.

| Target | Additional evidence |
| --- | --- |
| OPERATIONAL | Use for a documented operating explanation or other authorized non-code remedy. Check `expected` in the identified environment. |
| REPAIR | Supply the protected verification UUID. ResolveEngine rechecks the baseline and actual candidate receipt. Review must bind the exact approved candidate. Deliver that candidate digest and attest the original reproduction and regressions in the target environment. |
| PRODUCT | Use the current approved revision and released plan. Every required ticket must be complete. Load mandatory criteria as `requirement.criterion`. Work changes invalidate earlier delivery evidence. |
| DUPLICATE | A confirmed canonical issue must have a current closure. Its closure identity is pinned. Validate this reporter independently. |

Metrics require a distinct `metric.<key>` attestation. Record the actual
value, matching population and unit, measurement interval, workload
comparison, limitations and judgment. The service checks direction against
the observed baseline and numeric target. It requires a completed period
after delivery at least as long as the ISO date range in the metric window.
An unknown baseline or unparseable window requires a revised measurement
plan. Comparability and truth of human observations still require review.
There is no override for an unmeasured product benefit.

## Reopening and recurrence

A withdrawal of confirmation after closure uses `reopen`. Preserve the
prior closure, response, attempts and hypotheses. The service flags the
associated candidate as disputed, advances the cycle, informs the owner
and schedules tracking. A human decides whether to start another investigation
and what changed. Prior verification cannot authorize a different digest.
A separate recurrence can be linked to the earlier issue with its rationale.

Potential, related and distinct links preserve human judgment. Confirmation
of a duplicate or recurrence requires an administrator. Canonical changes
serialize within the tenant, reject cycles and self-links, and require issue
visibility. A linked requester may receive a generic update when related
work closes. That update contains no canonical report, identity or private
technical information.

A typical product path runs from approval through ticket tracking, delivery,
measurement, validation and closure. An operational explanation can go
directly from investigation to a proposed resolution. A failed validation
returns to BLOCKED. A later recurrence can go from CLOSED through REOPENED
to deliberate reinvestigation.
