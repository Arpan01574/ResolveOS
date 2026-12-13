# Engineering verification

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

[ResolveEngine](../architecture/ENGINEERING_ARCHITECTURE.md) ran three controlled workflows against the same approved CRM snapshot. Scripted decisions supplied the edits. The protected evaluator ran in Docker and verified each candidate in an independent workspace.

## Protected workflows

| Workflow | Protected checks passed in order | Final recovered | Controls preserved | Total sandbox time |
| --- | --- | ---: | ---: | ---: |
| A · collection totals | 5/8 → 8/8 | 3 | 5 | 21.467 s |
| B · exclusive date boundary | 5/6 → 6/6 | 1 | 5 | 21.077 s |
| C · partial then fresh attempt | 5/8 → 6/8 → 8/8 | 3 | 5 | 32.484 s |

Seven executions covered three baselines and four candidates. In workflow C, pending and refunded payments still failed after the first edit. The workflow recorded a reflection and tested the complete reference edit in a new workspace. All three workflows stopped for human review.

In the [live investigation](../FINAL_EVALUATION.md#accepted-dashboard-decision), the model searched the approved repository, located the collection aggregator and opened its implementation. The controlled Docker results above apply only to the supplied edits.

## Failure and authorization checks

| Condition | Expected response |
|---|---|
| No matching verification profile | Record insufficient verification and preserve the proposed change for inspection. |
| Docker unavailable | Report an infrastructure failure. Never run the candidate directly on the host. |
| A previously passing policy test fails | Reject the candidate even if it fixes the target defect. |
| Candidate, receipt or approval binding changes | Invalidate the pending decision and retain the old record. |
| Worker stops after reserving an operation | Reconcile the receipt once. An ambiguous outcome needs inspection before retry. |
| An external write has an uncertain outcome | Use read-only reconciliation. The [publisher tests](../operations/GITHUB_INTEGRATION.md) used controlled responses. |

## Reproduce the checks

Follow [development setup](../engineering/DEVELOPMENT.md) and prepare the [protected images](../guides/INSTALLATION.md#verification). The first command exercises software contracts. The Docker commands require a working Linux engine.

```powershell
uv run --locked --group semantic python -m evaluation_fixtures.engineering.runner
uv run --locked --group semantic python -m evaluation_fixtures.crm.evaluate
uv run --locked --group semantic python -m evaluation_fixtures.engineering.runner --docker
```

See [Docker observations](DOCKER_VERIFICATION.md) and the [repair workflow](../engineering/REPAIR_WORKFLOW.md) for scope, review and teardown.
