# Operating limits

[Documentation](README.md) · [Project overview](../README.md)

ResolveOS targets a trusted local installation with synthetic records. The [results](FINAL_EVALUATION.md) distinguish software checks, controlled workflows and live inference.

## Presentation mode

The [Studio launcher](guides/BROWSER_GUIDE.md) uses synthetic accounts and disables inference, background resume and publication. Submitting an issue still persists data. The quick launcher does not start a tracking worker. The [local player](assets/demo/index.html) runs from a checkout. Repository viewers may offer the recordings as downloads.

## What remains unproven

**The live dashboard issue remains open.** Qwen accepted the bug classification and engineering handoff. The agent read four functions, including a partial excerpt. The live continuation reused six source citations. Repeated reads and provider format errors exhausted one allocation. Safeguard denied the next proposal before protected reproduction. A model-generated patch, protected verification of that patch, independent review, human approval and delivery remain unverified.

An initial live trial repeated one answered question in four cases. In a later round, three of eight follow-ups were redundant and two partially overlapped earlier answers. These samples cannot establish general accuracy. Reviewed knowledge reuse requires an authorized source that is still current.

Repeated questions can persist even when the latest stakeholder response is present. In a follow-up round, seven of eight questions repeated known uncertainties. In the productivity case, the agent rechecked the measurements and search results after clarification. Current automation remains unknown. Its latest finding is provisional. The smaller follow-up requests for productivity and file generation still need live verification.

The five scenarios exercise local software with synthetic people, controlled decisions and real services. A fixture supplied the engineering objective and edits. A human still needs to judge relevance, business intent and release authority. The four independently graded cases have no completed decision. There is no blind live accuracy estimate, genuine stakeholder sign-off, verified productivity improvement or production reliability result.

## Operating envelope

| Boundary | Consequence and mitigation |
|---|---|
| [Provider](intelligence/LLM_CONFIGURATION.md) | A configured role does not imply successful inference. Models can refuse a schema, contradict a source or exhaust context. Missing usage stays unknown. Conservative reservations and the shared host ledger can stop work early. A credential change cannot reset accounting. Billing and synthetic scope require operator confirmation. |
| [Memory](architecture/MEMORY_ARCHITECTURE.md) | English MiniLM, short passages, exact scans and heuristic thresholds suit small corpora. Hybrid ranking trailed semantic MRR. The 20-question set is a development sample. Structured conflicts and citation checks miss some paraphrases and semantic errors. Review provenance and freshness. |
| [Agent](engineering/AGENT_EXECUTION.md) | Classifications and issue status can differ. Reassessment needs current evidence. Authorization, coverage and run budgets can narrow or stop a branch. A missing result requires reconciliation before retry. |
| [Engineering](engineering/REPAIR_WORKFLOW.md) | One approved CollectCRM layout per process, three fixed coverage profiles, approximate static call matching and a narrow edit allowlist. A passing suite only covers its tested behaviours. Unsupported changes require manual review. |
| [Product](product/PRD_WORKFLOW.md) | One document and one appointed reviewer at a time per issue. Conflicts depend on explicit positions or proposed pairs. Edits must fit 100 revisions, 64 KB per document, 24 requirements, eight proposals per revision and 32 tickets per plan. Check disclosure and revision before review. |
| [Ownership](operations/WORKER_OPERATIONS.md) | Single-host workers poll per organization. Jobs, leases and retries reduce duplicate work. A failed job and the subsequent admin alert can commit separately. Check dead jobs directly. Unsupported measurements and uncertain external effects require manual reconciliation. |
| [Interface](guides/FRONTEND_GUIDE.md) | The local preview disables inference and publication. Browser sessions and some counters are process-local. Chrome tests used synthetic data. Other platforms, browsers, assistive technologies and sustained concurrent load need further testing. |

Current memory is bounded to 200 active records and 100 open conflicts. Context reads can hold an issue lock. Technical runs index one batch at a time. Curators must check private content, retention and relevance. The local sandbox retains operator-writable artifacts with workspace limits and no global expiry. Preserve relevant receipts during review.

## Trust and deployment

* **Input screening.** The [CPU evaluation](FINAL_EVALUATION.md#security-and-reliability) covers a small set of synthetic inputs. Other languages, obfuscation and unseen attacks can produce errors. Local screening still requires hosted reasoning, safety and review for live work.
* **Identity and data.** The application scopes SQL queries and uses composite references. PostgreSQL row-level security is absent. Privileged operators can alter state. Revocation cannot cancel already authorized work. Local password provisioning lacks enterprise identity, MFA and a full account recovery flow.
* **Execution.** The single-organization CRM uses synthetic records, a shared local demo credential and two deliberate defects. Docker needs a trusted daemon, reviewed images and a dedicated host. [Local probes](security/SANDBOX.md) cover selected controls. Shared kernels, host administrators, resource contention and abrupt controller failure remain risks.
* **Delivery.** Recorded remote observations use controlled transports. No authorized external pull request, hosted CI, production deployment or independent business validation was observed. A correctly bound delivery record cannot establish the truth of a human report.
* **Operations.** Keep the HTTP services on loopback. Production would require transport security, stronger identity, off-host audit retention, host isolation, multi-host accounting and tested disaster recovery. A database restore alone cannot restore provider history. [Recovery procedure](operations/BACKUP_AND_RECOVERY.md).
