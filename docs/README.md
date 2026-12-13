# ResolveOS documentation

ResolveOS turns an issue report into an investigation, a reviewable decision and a record of what happened next. Start with the [product tour](../README.md#product-tour) or [run the local demo](guides/INSTALLATION.md).

## Choose a guide

| I want to… | Start here |
|---|---|
| See the application | [Player and chapters](guides/EVALUATION_GUIDE.md) · [Sign in and follow a report](guides/BROWSER_GUIDE.md) · [Fixed-port setup](guides/FRONTEND_GUIDE.md) |
| Run or extend the project | [Installation](guides/INSTALLATION.md) · [Development](engineering/DEVELOPMENT.md) · [API walkthrough](guides/DEMO_RUNBOOK.md) |
| Trace a request through the code | [Technical walkthrough](guides/TECHNICAL_WALKTHROUGH.md) · [System architecture](architecture/ARCHITECTURE.md) |
| Evaluate the evidence | [Recorded results](FINAL_EVALUATION.md) · [Aggregate JSON](results/summary.json) · [Agent checks](evaluation/AGENT_EVALUATION.md) · [Limitations](LIMITATIONS.md) |

## Architecture

| Area | Design | Using the component |
|---|---|---|
| Investigation | [ResolveCore](architecture/AGENT_ARCHITECTURE.md) | [Run an investigation](engineering/AGENT_EXECUTION.md) · [Model roles](intelligence/MULTI_MODEL.md) · [Provider settings](intelligence/LLM_CONFIGURATION.md) |
| Memory | [ResolveMemory](architecture/MEMORY_ARCHITECTURE.md) | [Retrieval](engineering/RETRIEVAL.md) · [Research foundations](intelligence/RESEARCH.md) |
| Engineering | [ResolveEngine](architecture/ENGINEERING_ARCHITECTURE.md) | [Repair workflow](engineering/REPAIR_WORKFLOW.md) · [CollectCRM](engineering/CRM.md) · [Defect environment](engineering/DEFECT_ENVIRONMENT.md) |
| Product | [ResolveProduct](architecture/PRODUCT_ARCHITECTURE.md) | [Requirements](product/REQUIREMENTS.md) · [PRD workflow](product/PRD_WORKFLOW.md) · [Governance](product/PRODUCT_GOVERNANCE.md) |
| Ownership | [ResolveFlow](architecture/OWNERSHIP_ARCHITECTURE.md) | [Issue lifecycle](product/ISSUE_LIFECYCLE.md) · [Worker operations](operations/WORKER_OPERATIONS.md) |
| Interface | [Browser architecture](architecture/UI_ARCHITECTURE.md) | [Design system](product/DESIGN_SYSTEM.md) · [Browser guide](guides/FRONTEND_GUIDE.md) |

## Evaluation

| Area | Supporting material |
|---|---|
| Scope | [Acceptance criteria](evaluation/ACCEPTANCE.md) · [Requirements and test coverage](evaluation/TRACEABILITY.md) · [Verification methods](evaluation/VERIFICATION_NOTES.md) |
| Reasoning and memory | [Decision contracts](evaluation/AGENT_EVALUATION.md) · [Retrieval and visibility](evaluation/MEMORY_EVALUATION.md) |
| Repair and isolation | [Engineering workflows](evaluation/ENGINEERING_EVALUATION.md) · [Docker verification](evaluation/DOCKER_VERIFICATION.md) · [Reliability](evaluation/RELIABILITY_EVALUATION.md) |
| Product and delivery | [Product decisions](evaluation/PRODUCT_EVALUATION.md) · [Ownership](evaluation/OWNERSHIP_EVALUATION.md) |
| Browser | [API coverage](evaluation/UI_COVERAGE.md) · [Browser journeys](evaluation/UI_EVALUATION.md) |

## Security and operations

* [Security controls](security/SECURITY.md) · [Access matrix](security/SECURITY_AUDIT.md) · [Threat model](security/THREAT_MODEL.md) · [Docker sandbox](security/SANDBOX.md) · [Capability registry](capabilities.json)
* [Operations](operations/OPERATIONS.md) · [Backup and recovery](operations/BACKUP_AND_RECOVERY.md) · [Retention](security/RETENTION.md) · [GitHub integration](operations/GITHUB_INTEGRATION.md)

## Project status

The local demo runs with synthetic records and inference disabled. Protected Docker tests exercised supplied patches. A separate [live investigation](FINAL_EVALUATION.md#accepted-dashboard-decision) reached an independently reviewed classification and engineering handoff.

## Open work

The live issue still needs a source-backed diagnosis, a generated repair, protected verification and independent review. Publication, stakeholder approval and requester acceptance each require separate authorization. See [what remains unproven](LIMITATIONS.md#what-remains-unproven).
