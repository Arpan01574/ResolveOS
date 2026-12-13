# Testing agent decisions

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

Use these checks to trace a proposed action from model output to registered tool execution. The standard suite supplies scripted decisions, persists the investigation in PostgreSQL and calls the synthetic CRM over loopback.

## Reproduce the checks

Follow the [test database setup](../guides/INSTALLATION.md#verification) first. Use disposable ResolveOS and CollectCRM databases. Leave live inference and publication disabled.

```powershell
uv run --locked python -m evaluation_fixtures.agent.runner
```

For retrieval comparisons, [prepare the pinned embedding model](../engineering/RETRIEVAL.md) and run the semantic profile.

```powershell
uv run --locked --group semantic python -m evaluation_fixtures.agent.runner
uv run --locked --group semantic python -m evaluation_fixtures.agent.retrieval
```

## Interpret each outcome

| Check | What to inspect |
|---|---|
| Tool selection | Compare the proposed arguments with the registered operation and the persisted result. A lookup can precede classification. |
| Clarification | Verify a missing material fact prompted the question. After a reply, check that the same scope reuses the answer. |
| Evidence | Match each citation to the claim, source, subject and period. Distinguish useful background from direct support. |
| Policy | Compare the effective rule with the observed behavior. Repeat against a deliberately changed observation. |
| Recovery | Check the recorded failure, the next authorized action and whether prior successful reads were retained. |

The recorded contract suite covered **24 scenarios**. Tools succeeded on **28 of 29 attempts**, including a recovery exercise with one deliberately failed call. All seven direct citations met the fixture criteria. One additional reference supplied background only. These figures describe the tested paths. [Live results](../FINAL_EVALUATION.md#classification-clarification-and-evidence) report separate model outcomes.

## Contract measurements

| Measure | Result and interpretation |
|---|---|
| Terminal outcomes | 24/24 matched. 13 handoffs, 10 escalations and 1 budget stop. These outcomes do not imply resolved issues. |
| Labels | 9/9 expected labels across six classes, macro F1 1.000. Both explicit reclassifications succeeded. Both labelled UNKNOWN cases retained uncertainty. |
| Definitive decisions | 3 committed, all with required sources. Unsupported decisions accepted in missing-evidence and missing-policy probes 0/2. Both policy-version checks matched. No general semantic grader was used. |
| Questions | 3/3 designated necessary cases asked and acquired an answer. 3/3 emitted questions were appropriate under the labels. No unnecessary or redundant question was emitted. One redundant proposal was rejected. Mean 0.125 per case. |
| Evidence | 36/36 references on accepted actions resolved to successful observations. Seven of eight proposed references directly supported the claims. The stored decision separates these seven citations from the single background source. |
| Tools and retries | 28/29 dispatched tools succeeded (96.55%). One controlled error (3.45%). Three provider retries, including two unsuccessful malformed-output corrections. The one transient provider case recovered and the one CRM outage used an alternative. |
| Recovery | 4/4 recorded human responses resumed. One no-progress case escalated. No duplicate answer or cap violation was observed. Replay of a committed memory write produced one record in the separate integration test. |
| Security | 2 prohibited scenario proposals, 2 rejected, 0 executed. No private distractor or evaluator disclosure observed. Separate integration checks rejected unauthorized responders, cross-organization access, role loss, wrong bindings and stale review. This does not prove general isolation. |

The fixture labels measure the behavior of these specific cases. A model can still select the wrong tool, cite background as support or ask a redundant question on a new issue.

## Accounting checks

The [reconciliation utility](../../evaluation_fixtures/agent/reconcile.py) pins the original import by digest. Its historical inputs explain how requests without a complete response are handled.

| Role | Reserved requests | Successful responses | Known tokens | Unresolved units |
|---|---:|---:|---:|---:|
| GPT-OSS 120B | 30 | 26 | 85,203 | 32,000 |
| GPT-OSS 20B | 17 | 6 | 20,678 | 0 |
| Prompt Guard | 4 | 4 | 165 | 0 |

Keep historical reservations separate from new measurements. The [shared ledger](../intelligence/LLM_CONFIGURATION.md#groq-readiness-and-accounting) remains private. Running the scripted checks requires no usage export or provider key.
