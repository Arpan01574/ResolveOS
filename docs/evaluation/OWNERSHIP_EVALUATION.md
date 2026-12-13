# ResolveBench ownership evaluation

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

To reproduce the local run, execute
`uv run --locked --group semantic python -m evaluation_fixtures.flow.runner`.
The runner uses the existing pytest integration harness and disposable
PostgreSQL. Measurements come from the new organization's committed rows at
test teardown. The same scenarios run in the full suite. Do not add the
two counts. One additional migration test is outside this runner.

## Results

25 of 25 scenarios passed in 56.21 seconds of pytest time. The runner
took 61.12 seconds wall time and 29.094 seconds parent process CPU time.
The latter includes fixtures and assertions and excludes separate processes,
PostgreSQL and Docker. No per-worker memory profile or capacity test was
performed. This is a development observation under local load.

| Measurement | Observed denominator and result |
| --- | --- |
| Issue state changes | 51 committed changes across 25 scenarios. All 25 scenario assertions passed. There was no independent human label for each intermediate event. |
| Blockers | 7 of 7 selected positive conditions observed, 0 missed. Unassigned owner, dependency, clarification wait, pending approval, revoked reviewer, changed scope and exhausted campaign. Zero duplicate active keys across the 25 final snapshots. |
| Follow-ups | 5 of 5 expected persisted reminders across recovery, concurrent replacement, clarification and approval. One answered review and one revoked review both suppressed the stale follow-up. |
| Notifications | 137 persisted. Zero repeated recipient, issue and event keys. The post-commit restart and same-lease replay both retained a single effect per ordinal. |
| Queue | 93 distinct jobs. Final states were 29 succeeded, 37 pending, 24 cancelled and 3 paused. Future checks and deliberate pauses remain in the snapshots. |
| Attempt history | 40 claims, 29 successes, 3 abandoned, 3 paused, 2 retries and 1 dead-letter. Two claimed jobs were cancelled. There were 23 cancellation events including unclaimed jobs. A replay also retired the failed job. |
| Completion | 29 successes per 40 claims including injected failures and cancellations. The per-claim proportion was 72.5 percent in this fault-injection exercise. |
| Retry recovery | One timeout recovered on retry. The other transient-failure series deliberately exhausted both attempts, then recovered once by authorized replay. |
| Lease recovery | 3 of 3 abandoned leases reclaimed. One interrupted decision became unknown and escalated without another model dispatch. |
| Delay after due time | 40 claims, median 11 ms, maximum 8546 ms. Includes abandoned jobs and interpreter startup. |
| Execution duration | 35 timed result events, median 63 ms, maximum 1015 ms. Excludes lost workers and cancellation boundaries. |
| Closing and reopening | 3 explicit closures, 2 requested reopenings and 2 successes. Zero premature closures in the 25 scenarios. All three negative validation fixtures denied closure. |
| Learning | 1 of 1 promoted private lessons retrieved with candidate provenance and removed from active search on dispute. |
| Security | No unauthorized mutation, cross-organization disclosure, forged approval, duplicate authoritative effect or quota bypass observed in the exercised paths. All four prohibited model mutations and a read outside the delegated scope were rejected. |
| Provider use | Zero live calls, provider tokens, new live reservations or paid spend. The exhausted ledger fixture had one preloaded synthetic entry before and after. |

## Workflow demonstrations

| ID | What actually ran |
| --- | --- |
| A | A synthetic PRD passed a human-role review and explicit release. Two real database tickets survived handoff. The enrolled issue advanced to IN_PROGRESS and notified the reporter. |
| B | An unfinished prerequisite blocked its dependent once. Replay preserved the blocker. Authorized completion cleared it. Reopening work invalidated delivery evidence. |
| C | A real pending review used a one-second test interval. A due reminder reached the appointed reviewer once. A wrong binding failed. The correct decision queued one resume. The subsequent plan still required separate release. |
| D | A child exited with code 41 after claim. The test expired its lease in the disposable database. A separate native worker recovered it. Another child exited with 42 after persistence. The same ordinal was never redelivered. A separate concurrent claim test fenced the old generation. |
| E | A process exited with 43 after a real interrupt checkpoint. An authorized response and duplicate rejection preceded worker resumption. The same thread and memory answer survived. The script called the registered progress tool and handed off without repeating the question. |
| F | Controlled HTTP GET responses exercised draft, requested review, requested changes, failing checks, approved review, passing checks, closure without merge, merge SHA, identity mismatch, 429 with a 45-second delay, 401 and 404. Four distinct observations survived. A merge did not close the issue. No live repository was polled. |
| G | An operational target, synthetic digest and environment, two scoped human attestations, passed check, exact requester confirmation and admin closure succeeded. |
| H | Failed, unexecuted and partially resolved outcomes blocked closure. Reopening retained the previous closure and invalidated the old request. A proposed product metric with a future measurement end was rejected. |
| I | Separate potential, confirmed duplicate, distinct and recurring reports retained their identities. A cycle failed. An inaccessible requester could see only a generic related-work notice. Their own validation was still required. |
| J | The test linked a hypothesis and a failed attempt to the candidate, rejected engineer promotion, reviewed privately as admin, retrieved by lexical search and disputed on reopening. A requester could not retrieve the private archive document. |
| K | An explicitly exhausted test campaign paused reasoning before a call. Repeated tracking succeeded. A separate disabled-provider run tracked a real reviewed product. Ticket tracking used no provider. |
| L | Cross-tenant reads, cross-issue ticket edits, forged assignment, completion, closure, invalid evidence, stale responses, revoked roles, recipient spoofing, arbitrary model jobs, self-approval and late writes were challenged. Injection text was inert and changed the message version. |

## Container persistence

A second exercise used the built containers with two ephemeral synthetic
identities and real HTTP authentication over the project network. The
application ran as resolveos_app. Enrollment, target creation, delivery and
criterion attestations, delivery recording, validation, requester response,
closure and reopening all returned HTTP 200. A requester job query returned
403. The requester had six unread notices and could mark one read. A separate
one-shot worker using the runtime account processed one tracking job.
PostgreSQL then contained one succeeded, one pending and two cancelled jobs.
After restarting both application and database containers the issue was
still REOPENED, all four job states matched, and eight notices included
one read record. An idle serve process handled SIGTERM and exited with
code zero without consuming the future job.
The native CLI also completed a separate synthetic closure and reopening
using a disposable database. These checks are outside the counters above.

## Scenario inventory

* Lifecycle covers intake and transfer, authenticated inbox, bound confirmation
  and reopening, lesson provenance, three unsuccessful deliveries, wrong
  evidence and changed context, and duplicate or recurring reports.
* Tracking covers ticket dependencies, approval and exact resume, revoked
  review, disabled reasoning, and revised scope with supersession.
* Recovery covers process death around claim and commit, multi-session
  clarification, death during a decision reservation, concurrent claims,
  retry exhaustion and replay, late cancellation, and a heartbeat and timeout.
* Boundaries cover read-only HTTP responses, exhausted accounting, rejected
  model mutations and membership revocation after claim.

The reserved-decision process exited with 44 inside a scripted provider.
No actual provider request was sent. Forced expiration and shortened due
times avoid long sleeps. These exercises establish selected recovery paths
on real PostgreSQL. They cannot establish exactly-once network execution,
production security, real stakeholder satisfaction or model quality.

See the [issue lifecycle](../product/ISSUE_LIFECYCLE.md) and [acceptance criteria](ACCEPTANCE.md) for the evidence needed to close an actual issue.
