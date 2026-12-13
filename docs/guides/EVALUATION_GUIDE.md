# Evaluation materials

Start with the [project overview](../../README.md), [local installation](INSTALLATION.md) and [five requested demonstrations](../FINAL_EVALUATION.md#five-mandatory-cases). This index describes the checked-out source. Earlier external bundles and screenshots represent the revisions at which they were produced.

## Recorded demonstrations

| Download | Duration | What the recording shows |
|---|---:|---|
| [Report and assignment](../assets/demo/ResolveOS-intake.webm) | 0:44 | A requester submits the original ambiguous report. An administrator assigns the owner. Inference remains disabled. |
| [Application tour](../assets/demo/ResolveOS-demo.webm) | 5:09 | Pending clarification, two controlled repair attempts, policy, product decisions, tracking and the inbox. The tour contains older evaluation counters. |

Both recordings are silent 1440 × 900 WebM files from synthetic browser sessions. Download the raw files if the repository viewer cannot play them. [Stills](../assets/screenshots) are available for a low-bandwidth review.

## Video chapters

The [intake clip](../assets/demo/ResolveOS-intake.webm) follows a new report. The [application tour](../assets/demo/ResolveOS-demo.webm) uses a separate issue with recorded decisions. The [evaluation](../FINAL_EVALUATION.md) explains what ran live and what used controlled inputs.

| Playback | Intake and assignment |
|---|---|
| 0:00–0:18 | A reporter describes a discrepancy. The conversation shows that model replies are paused. |
| 0:18–0:34 | Refresh confirms persistence. An administrator assigns the issue and records a reason. |
| 0:34–0:44 | The engineer opens the same issue and checks ownership. |

| Playback | Application tour |
|---|---|
| 0:00–0:36 | Overview, issue intake and a request for clarification |
| 0:36–1:21 | Dashboard timeline, first candidate and failed checks |
| 1:21–2:11 | Revised hypothesis, protected verification, diff and review |
| 2:11–2:25 | Calling policy and expected behavior |
| 2:25–3:26 | Productivity goals, requirements, success measures and version comparison |
| 3:26–3:55 | Conflicting access requests and approvals |
| 3:55–4:30 | Issue ownership, dependencies and delivery evidence |
| 4:30–5:09 | Knowledge, operations and engineer notifications |

<details>
<summary>SHA-256 of the original recordings</summary>

```text
9335797e018f3f6c15d3fe51f3291aba2b3506c56acef1afe7dcb2d3f7adcbf8  ResolveOS-intake.webm
fcfb62733cf8a439858e08b32608d2e5964d6348e4dccb7dd3878517b269c091  ResolveOS-demo.webm
```

</details>

## Review map

| Deliverable | Starting point |
|---|---|
| Working software | [ResolveOS](../../src/resolveos), [CollectCRM](../../sample_crm), [lockfile](../../uv.lock), [blank configuration names](../../.env.example) |
| Design and research | [Architecture](../architecture/ARCHITECTURE.md), [research](../intelligence/RESEARCH.md), [walkthrough](TECHNICAL_WALKTHROUGH.md) |
| Evaluation | [Results](../FINAL_EVALUATION.md), [execution receipts](../results), [operator harness](../../evaluation_fixtures/final), [traceability](../evaluation/TRACEABILITY.md) |
| Trust and operations | [Sandbox](../security/SANDBOX.md), [security](../security/SECURITY.md), [limitations](../LIMITATIONS.md), [acceptance](../evaluation/ACCEPTANCE.md) |

Use `git log --oneline --graph` in a full authorized checkout to inspect development history. Treat earlier configuration history as sensitive. Review all refs and historical objects separately before distributing a repository or bundle. A clean working tree alone does not establish historical safety. Keep private environments, accounts, quota storage and operational artifacts out of submission packages.
