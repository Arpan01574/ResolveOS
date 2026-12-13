# Limits of the current system

[Recorded results](FINAL_EVALUATION.md) · [Deployment risks](security/THREAT_MODEL.md) · [Open work](README.md#open-work)

## What remains unproven

**The live dashboard investigation stopped before an accepted classification.** Two reads confirmed the discrepancy. The initial independent verifier returned `json_validate_failed` twice. Separate verifier controls later passed, but linked recovery produced an ambiguous classification and the daily guard denied escalation. No live specialist handoff, patch, independent patch verdict, approval, deployment or reporter confirmation followed. The review queue keeps the unresolved issue visible.

The five scenarios exercise local software with synthetic people, controlled decisions and real services. A fixture supplied the engineering objective and edits. A human still needs to judge relevance, business intent and release authority. There is no blind live accuracy estimate, genuine stakeholder sign-off, verified productivity improvement or production reliability result.

## Operating envelope

| Boundary | Consequence and mitigation |
|---|---|
| [Provider](intelligence/LLM_CONFIGURATION.md) | A configured role does not imply successful inference. Models can refuse a schema, contradict a source or exhaust context. Missing usage stays unknown. Conservative reservations and the shared host ledger can stop work early. A credential change cannot reset accounting. Billing and synthetic scope require operator confirmation. |
| [Memory](architecture/MEMORY_ARCHITECTURE.md) | English MiniLM, short passages, exact scans and heuristic thresholds suit small corpora. Hybrid ranking trailed semantic MRR. The 20-question set is a development sample. Structured conflicts and citation checks miss some paraphrases and semantic errors. Review provenance and freshness. |
| [Agent](engineering/AGENT_EXECUTION.md) | Classifications and issue status can differ. Reassessment needs current evidence. Authorization, coverage and run budgets can narrow or stop a branch. A missing result requires reconciliation before retry. |
| [Engineering](engineering/REPAIR_WORKFLOW.md) | One approved CollectCRM layout per process, three fixed coverage profiles, approximate static call matching and a narrow edit allowlist. A passing suite only covers its tested behaviours. Unsupported changes require manual review. |
| [Product](product/PRD_WORKFLOW.md) | One document and one appointed reviewer at a time per issue. Conflicts depend on explicit positions or proposed pairs. Edits must fit 100 revisions, 64 KB per document, 24 requirements, eight proposals per revision and 32 tickets per plan. Check disclosure and revision before review. |
| [Ownership](operations/WORKER_OPERATIONS.md) | Single-host workers poll per organization. Jobs, leases and retries reduce duplicate work. A failed job and the subsequent admin alert can commit separately. Check dead jobs directly. Unsupported measurements and uncertain external effects require manual reconciliation. |
| [Interface](evaluation/UI_EVALUATION.md) | The local preview disables inference and publication. Browser sessions and some counters are process-local. Chrome tests used synthetic data. Other platforms, browsers, assistive technologies and sustained concurrent load need further testing. |

Current memory is bounded to 200 active records and 100 open conflicts. Context reads can hold an issue lock. Technical runs index one batch at a time. Curators must check private content, retention and relevance. The local sandbox retains operator-writable artifacts with workspace limits and no global expiry. Preserve relevant receipts during review.

## Trust and deployment

* **Identity and data.** The application scopes SQL queries and uses composite references. PostgreSQL row-level security is absent. Privileged operators can alter state. Revocation cannot cancel already authorized work. Local password provisioning lacks enterprise identity, MFA and a full account recovery flow.
* **Execution.** The single-organization CRM uses synthetic records, a shared local demo credential and two deliberate defects. Docker needs a trusted daemon, reviewed images and a dedicated host. [Local probes](security/SANDBOX.md) cover selected controls. Shared kernels, host administrators, resource contention and abrupt controller failure remain risks.
* **Delivery.** Recorded remote observations use controlled transports. No authorized external pull request, hosted CI, production deployment or independent business validation was observed. A correctly bound delivery record cannot establish the truth of a human report.
* **Operations.** Keep the HTTP services on loopback. Production would require transport security, stronger identity, off-host audit retention, host isolation, multi-host accounting and tested disaster recovery. A database restore alone cannot restore provider history. [Recovery procedure](operations/BACKUP_AND_RECOVERY.md).

A clean checkout does not clear historical configuration risk. Review any history intended for publication independently. The supplied recordings are silent. Older onscreen counters show their capture date.
