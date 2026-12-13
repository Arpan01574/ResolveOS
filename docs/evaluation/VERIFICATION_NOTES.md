# Verification methods

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

The [test map](TRACEABILITY.md) links each capability to its implementation and checks. Run the [local suite](../guides/INSTALLATION.md#verification) before interpreting results.

| Evidence | What to check |
|---|---|
| Scripted decisions | Match the proposed action, actual registered operation and persisted outcome. Scripted calls do not contribute to live token usage. |
| Protected Docker execution | Bind the baseline, candidate digest, workspace, image identities, protected observations and cleanup result. A passing process exit alone is insufficient. |
| Live model response | Require a provider result, validated decision and matching action journal. Count retries and responses without usage. |
| Human decision | Check the actor, action, revision and authorization at the time of submission. |
| External effect | Confirm the exact authorized destination and read back its state before recording success. |

## Context reuse experiment

The same six-step test_gateway_envelopes control ran before and after the
changes on disposable PostgreSQL. Instrumentation counted Screen.context
calls to the controlled Session.ask transport, input bytes and serialized
request estimates. In the checkpoint variant a fresh Screen instance was
constructed for every step, keeping the same run, organization and process.
All proposal and classifier responses in this comparison came from fixtures.
No provider tokens or Docker verdicts are inferred from it.

| Measurement | Previous | Optimized |
| --- | ---: | ---: |
| Screens with one continuous provider | 34 | 34 |
| Screens rebuilding the provider each step | 80 | 34 |
| Reconstructed screens by step | 4, 6, 13, 17, 18, 22 | 4, 2, 7, 4, 3, 14 |
| Whole-input cache hits / misses | Uninstrumented | 23 / 10 |
| 20B / 120B decision calls | 0 / 6 | 4 / 2 |
| Independent review / safety calls | 1 / 6 | 1 / 6 |
| Total simulated requests on reconstructed path | 93 | 47 |
| Serialized context bytes across six steps | 44,987 | 44,095 |
| Largest decision reservation estimate | 7,307 | 7,118 |

This avoided 46 repeated screening windows in the reconstructed path.
The earlier simulated 93 calls counted demand without an active provider
cap. An 80-request campaign would not authorize 93 requests. The final
instrumented contract ran in 7.11 seconds. Neither the estimates nor test
wall time predict live cost. See [the implementation notes](../intelligence/MULTI_MODEL.md)
for scope, routing, task allocations and bounded waiting.

## Crash recovery

The native suite restored a clarification across separate Python processes.
Duplicate answer and inactive run checks, cancellation after reservation and
stale approval checks passed. The additional Docker drill forced child exits
after run creation, action proposal, tool completion, workspace creation, patch
application, protected receipt creation before journaling and while awaiting
human review. The next process inspected a single verified candidate, two
workspaces, two executions, six decisions and six tools. Temporary
databases and test artifacts were removed after the exercise.

The graph checkpoint and proposed action identify where work resumes. A
completed receipt can be adopted without re-launching that operation. Missing
or ambiguous receipts require reconciliation. Cancellation cannot recall a
previously dispatched operation. The checks provide bounded replay evidence
at the listed points. There is no general exactly-once guarantee.

## Reporting limits

Retain raw execution receipts, detailed timings, private identities and quota state in restricted operator storage. The [aggregate report](../results/summary.json) contains selected measurements only. [Docker checks](DOCKER_VERIFICATION.md), [reliability tests](RELIABILITY_EVALUATION.md) and [agent contracts](AGENT_EVALUATION.md) cover different workloads and may overlap.
