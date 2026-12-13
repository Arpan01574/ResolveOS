# Requirements and test coverage

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

Use this map to find the implementation and the checks for each [user workflow](../product/REQUIREMENTS.md). The [acceptance criteria](ACCEPTANCE.md) identify where a model decision, human approval or external action is still required.

| Behavior | Implementation | Checks and interpretation |
|---|---|---|
| Capture intent, clarify gaps and classify from evidence | [Planner](../../src/resolveos/agent/planner.py) · [Decision checks](../../src/resolveos/agent/gates.py) | [Agent tests](../../tests/agent) · [Decision quality](AGENT_EVALUATION.md) |
| Preserve answers, find related issues and respect visibility | [Memory](../../src/resolveos/memory) | [Memory tests](../../tests/memory) · [Retrieval metrics](MEMORY_EVALUATION.md) |
| Compare a reported discrepancy with actual records | [Registered tools](../../src/resolveos/agent/tools.py) · [CRM diagnostics](../../sample_crm/diagnose.py) | [Baseline API tests](../../sample_crm/tests) · [Defect environment](../engineering/DEFECT_ENVIRONMENT.md) |
| Inspect source, isolate a candidate and check regressions | [Engineering](../../src/resolveos/engineering) · [Sandbox](../../src/resolveos/sandbox) | [Engineering tests](../../tests/engineering) · [Docker verification](DOCKER_VERIFICATION.md) |
| Recover from failure and require independent review | [Verification](../../src/resolveos/engineering/verification.py) · [Review](../../src/resolveos/engineering/review.py) | [Engineering workflows](ENGINEERING_EVALUATION.md) · [Interruption checks](VERIFICATION_NOTES.md) |
| Compare alternatives, resolve conflicting positions and issue tickets | [Product](../../src/resolveos/product) | [Product tests](../../tests/product) · [Revision and approval checks](PRODUCT_EVALUATION.md) |
| Track work, request feedback and reopen disputed outcomes | [Ownership](../../src/resolveos/flow) | [Lifecycle tests](../../tests/flow) · [Persistence checks](OWNERSHIP_EVALUATION.md) |
| Enforce access and handle resource limits | [Capabilities](../capabilities.json) · [Security controls](../security/SECURITY.md) | [Guard tests](../../tests/guard) · [Reliability evaluation](RELIABILITY_EVALUATION.md) |
| Present scoped actions across screen sizes | [Browser UI](../../src/resolveos/ui) | [UI tests](../../tests/ui) · [Permissions](UI_COVERAGE.md) · [Browser journeys](UI_EVALUATION.md) |

To reproduce the local checks, follow [installation and verification](../guides/INSTALLATION.md#verification). Compare with [recorded results](../FINAL_EVALUATION.md) before interpreting a test count as a measure of live performance.
