# Acceptance criteria

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

A verified intermediate step can still leave an issue open. This table separates each decision from the evidence required to advance it.

| Decision | Evidence required | Recorded outcome |
|---|---|---|
| Classify an issue | Clarified scope, observed behavior, applicable rule and independent evidence review | The [dashboard case](../FINAL_EVALUATION.md#accepted-dashboard-decision) passed. A separate live calling-policy comparison ended without a committed decision. |
| Accept a repair | Source-backed hypothesis, original edit, reproduction, protected regression checks and independent review of the same digest | [Supplied repairs](ENGINEERING_EVALUATION.md) passed Docker checks. The live specialist [inspected source](../FINAL_EVALUATION.md#accepted-dashboard-decision) but stopped before proposing an edit. |
| Approve product scope | Attributed stakeholder input, resolved conflicts and a decision on the exact revision | [Controlled approvals](PRODUCT_EVALUATION.md) worked. Live discovery ended without an approved PRD. |
| Publish and deliver | Authorized human approval, bound target, confirmed draft and delivery receipt | [Adapter tests](../operations/GITHUB_INTEGRATION.md) used controlled responses. No live publication or deployment occurred. |
| Close or reopen | Evidence against the original request, requester feedback and an authorized lifecycle decision | [Synthetic cases](OWNERSHIP_EVALUATION.md) covered both paths. The live dashboard issue remains open. |
| Reuse knowledge | Reviewed source, current authority and evidence of relevance to a new case | [Memory tests](MEMORY_EVALUATION.md) checked retrieval and disputed records. Live reuse after verified resolution remains open. |

## Reproduce the controlled journeys

The [six integration cases](../../tests/ui/offline_journeys.py) cover the five demonstration scenarios. They exercise authenticated APIs, PostgreSQL, the worker and browser actions. Engineering runs the protected Docker evaluator. Model decisions and reviewer responses are scripted, and publication uses a test adapter. These checks establish application behavior under known decisions. Live model acceptance requires separate evidence.

Start the [disposable test databases](../engineering/DEVELOPMENT.md#checks), prepare the [sandbox images](DOCKER_VERIFICATION.md), install Chrome and follow the [local Prompt Guard setup](../intelligence/LLM_CONFIGURATION.md#local-prompt-guard). Run from the repository root with the guard cache configured.

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/ui/offline_journeys.py
```

| Workflow | Result in the controlled run |
|---|---|
| Dashboard investigation and failed repair | A baseline reproduced in Docker. The first incomplete candidate failed pending and refunded checks. A distinct candidate passed all eight protected checks, including five regression controls. |
| Agent productivity | The local classifier screened the draft and its sources. The reviewer requested changes, approved the second revision and the release action created two tickets in the disposable database. |
| Calling policy and stakeholder conflict | The same reported restriction produced different findings when observed eligibility changed. The conflict case retained separate attributed positions. |
| Engineering review | Change requests and denials ran as separate cases. |

## Reading the results

Local tests establish how the application handles specific inputs. Model evaluation also requires a real decision from the configured provider. Human approval requires an authenticated person acting on the current revision. A scripted approval or controlled patch cannot satisfy that requirement.

See [workflow requirements](../product/REQUIREMENTS.md), the [test map](TRACEABILITY.md) and [operating limits](../LIMITATIONS.md).
