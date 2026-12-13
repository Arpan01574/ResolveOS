# ResolveOS documentation

[Project overview](../README.md) · [Install locally](guides/INSTALLATION.md) · [Run the demo](guides/DEMO_RUNBOOK.md) · [Check the evidence](FINAL_EVALUATION.md)

## Find a starting point

| I want to… | Start here | Then try |
|---|---|---|
| Evaluate ResolveOS | [Evaluator guide](guides/EVALUATION_GUIDE.md) | [Requirements](product/REQUIREMENTS.md) · [Traceability](evaluation/TRACEABILITY.md) · [Acceptance](evaluation/ACCEPTANCE.md) |
| Explore the interface | [Frontend guide](guides/FRONTEND_GUIDE.md) | [Technical walkthrough](guides/TECHNICAL_WALKTHROUGH.md) · [Design system](product/DESIGN_SYSTEM.md) |
| Present the demo | [Demo runbook](guides/DEMO_RUNBOOK.md) | [Video chapters](guides/EVALUATION_GUIDE.md#video-chapters) · [Screenshots](assets/screenshots/) |
| Contribute a change | [Development and tests](engineering/DEVELOPMENT.md) | [System architecture](architecture/ARCHITECTURE.md) · [Repair workflow](engineering/REPAIR_WORKFLOW.md) |
| Investigate a report | [Agent execution](engineering/AGENT_EXECUTION.md) | [CollectCRM](engineering/CRM.md) · [Repair workflow](engineering/REPAIR_WORKFLOW.md) · [Protected checks](engineering/DEFECT_ENVIRONMENT.md) |
| Decide what to build | [Issue lifecycle](product/ISSUE_LIFECYCLE.md) | [Requirements workflow](product/PRD_WORKFLOW.md) · [Product governance](product/PRODUCT_GOVERNANCE.md) |
| Configure inference | [Provider setup](intelligence/LLM_CONFIGURATION.md) | [Model routing](intelligence/MULTI_MODEL.md) · [Retrieval](engineering/RETRIEVAL.md) · [Research](intelligence/RESEARCH.md) |
| Run an installation | [Operations](operations/OPERATIONS.md) | [Workers](operations/WORKER_OPERATIONS.md) · [Recovery](operations/BACKUP_AND_RECOVERY.md) · [GitHub integration](operations/GITHUB_INTEGRATION.md) |
| Review security | [Security model](security/SECURITY.md) | [Threat model](security/THREAT_MODEL.md) · [Sandbox](security/SANDBOX.md) · [Retention](security/RETENTION.md) · [Audit](security/SECURITY_AUDIT.md) |

## Component reference

| Component | Design | Evaluation |
|---|---|---|
| ResolveCore | [Agent decisions](architecture/AGENT_ARCHITECTURE.md) | [Classification, clarification and evidence](evaluation/AGENT_EVALUATION.md) |
| ResolveMemory | [Hierarchical memory](architecture/MEMORY_ARCHITECTURE.md) | [Retrieval quality](evaluation/MEMORY_EVALUATION.md) |
| ResolveEngine | [Engineering loop](architecture/ENGINEERING_ARCHITECTURE.md) | [Candidate checks](evaluation/ENGINEERING_EVALUATION.md) · [Docker verification](evaluation/DOCKER_VERIFICATION.md) |
| ResolveProduct | [Versioned requirements](architecture/PRODUCT_ARCHITECTURE.md) | [Product scenarios](evaluation/PRODUCT_EVALUATION.md) |
| ResolveFlow | [Persistent ownership](architecture/OWNERSHIP_ARCHITECTURE.md) | [Ownership scenarios](evaluation/OWNERSHIP_EVALUATION.md) |
| ResolveGuard | [Security boundaries](security/SECURITY.md) | [Reliability checks](evaluation/RELIABILITY_EVALUATION.md) |
| Interface | [Browser architecture](architecture/UI_ARCHITECTURE.md) | [Browser journeys](evaluation/UI_EVALUATION.md) · [Coverage](evaluation/UI_COVERAGE.md) |

Use the [capability inventory](capabilities.json), [machine-readable results](results/) and [verification notes](evaluation/VERIFICATION_NOTES.md) to cross-check the [integrated evaluation](FINAL_EVALUATION.md).

## Project status

The local demo includes ten synthetic histories. Reporters can file issues and reply with inference disabled. Owners can investigate, request clarification and hand work to a specialist when the required checks pass.

| Area | Recorded outcome |
|---|---|
| Regression | [502 tests passed](results/layout-regression.json) with no failures or skips. |
| Interface | Twelve [browser journeys](evaluation/UI_EVALUATION.md) cover persistence, permissions, stale decisions and reopening. |
| Engineering | [Protected Docker evaluation](results/layout-protected.json) reproduced both CRM defects. The reference patches passed. The incomplete change failed the pending and refunded payment checks. |
| Live investigation | Two authorized CRM reads exposed a ₹30,000 discrepancy. The verifier rejected the first output. A linked run rechecked both observations and stopped at classification. No live patch reached review or publication. |

## Open work

1. Resume the dashboard investigation only after rechecking authority, quota and evidence freshness. Require a verified classification and handoff.
2. Evaluate repairs on frozen source without solution hints. Keep failed attempts, run protected checks and require independent review and human authorization for the exact change.
3. Measure performance on unseen tasks, paraphrases, contradictions and changed policies. Score evidence relevance, clarification, abstention, resource use and real product outcomes.
4. Exercise multi-host recovery, access revocation, external audit storage and reconciliation of remote actions. Review identity controls and isolation before wider deployment.

See [current limitations](LIMITATIONS.md) and [acceptance criteria](evaluation/ACCEPTANCE.md) before interpreting the results.
