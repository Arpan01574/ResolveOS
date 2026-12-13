# Requirements and verification

[Final acceptance gates](../evaluation/ACCEPTANCE.md) track intake, worker, live provider, human review and external prerequisites separately.

Use the [final requirement matrix](../evaluation/TRACEABILITY.md) for current implementation, evidence and open gates. The component reports give the test conditions and known limits.

[Interface coverage](../evaluation/UI_COVERAGE.md) maps surfaces to actual contracts, access and failure
states. [Browser results](../evaluation/UI_EVALUATION.md) trace A–L through real local sessions,
stored controlled runs, protected recovery, revision review and delivery feedback.
These exercises leave the live intelligence gates below unchanged.

[Reliability verification](../evaluation/RELIABILITY_EVALUATION.md) maps demonstrations A through K
to tenant isolation, typed delegation, adversarial proposals, evidence freshness,
worker restart, graceful degradation, database recovery, retention, observability,
concurrency and clean setup. The [audit](../security/SECURITY_AUDIT.md) distinguishes executed
checks from remaining deployment requirements.

[ResolveFlow evidence](../evaluation/OWNERSHIP_EVALUATION.md) covers ownership and worker recovery locally with real persistence and controlled actors. Remote work,
live reasoning and actual measured business outcomes remain separate.

[Product evidence](../evaluation/PRODUCT_EVALUATION.md) covers requirements and governance with
synthetic actors and scripted decisions. Actual live discovery and real business
sign-off remain open.

## Acceptance update

The [historical measurements](../evaluation/VERIFICATION_NOTES.md) preserve earlier provider and protected execution results. A3 has live read evidence.
A4 and S5 have real protected tests and controlled recovery. Their live
patch authorship, revision and publication milestones remain open. No
classification score is assigned to budget exits.

The table maps each requirement to its verification method and any remaining work.

| ID | Requirement | Status | Verification |
|---|---|---|---|
| F1 | Reproducible Python API, settings, typing and docs | Verified locally | uv sync, wheel, Ruff, Mypy and unit suite |
| F2 | PostgreSQL, pgvector, migrations and relational integrity | Verified locally | Fresh upgrade, downgrade, re-upgrade, vector query and constraint tests |
| F3 | Identity, membership, tenant boundaries and permissions | Verified locally | Login, spoofing, revocation and cross-tenant negatives |
| F4 | Persistent intake, messages, versioned audit and rollback | Verified locally | HTTP, failure injection, concurrency and TCP restart |
| F5 | Health, readiness, validation, structured logs and safe errors | Verified locally | Offline, missing schema, redaction and error tests |
| F6 | Compose runtime and GitHub Actions | Partial | [Compose builds, initialization and restart](../evaluation/DOCKER_VERIFICATION.md) passed locally. Hosted run outstanding |
| M7 | Structured versioned working context | Verified natively | Concurrent updates, answer references, pins, conflicts, rollback |
| M8 | Historical recall with evidence | Verified natively | Exact, temporal, full-text and vector retrieval, source integrity |
| M9 | Versioned archive | Verified natively | Effective policies, approved versus draft, scoped reindexing |
| M10 | Bounded context and consolidation | Verified natively | Compaction, overflow, private promotion, 20 questions and eight demonstrations |
| A1 | Understand incomplete intent, challenge assumptions, recall answers and avoid redundant prompts | Partial | Persisted questions, partial replies and duplicate rejection tested. Live question quality open |
| A2 | Revise bug, feature, enhancement, operational and duplicate classifications | Partial | All six labels and two evidence-based revisions exercised with scripted decisions |
| C1 | Independent CRM, synthetic storage, policy, dialer and metrics | Verified natively and in Docker | Fresh seed, PostgreSQL, TCP, API and diagnostics |
| C2 | Reproduce controlled report defects with regression checks | Baseline verified | Four expected assertion failures and five passing controls |
| C3 | Isolated workspace inspection, patching and reset | Verified locally | Traversal, links, atomicity, independence and digest tests |
| C4 | Docker execution and protected patch verification | Verified locally | [Measured isolation, timeout, cleanup, reference repairs and negative controls](../evaluation/DOCKER_VERIFICATION.md) |
| A3 | Inspect logs, APIs, data and code, reproduce and identify root cause | Scoped read tools verified, autonomous localization pending | Synthetic faults and provenance checks |
| A4 | Authorized patches, tests, PRs, recovery and evidence-based escalation | Partial | [Scripted workflows](../evaluation/ENGINEERING_EVALUATION.md) passed with real Docker evaluation and recovery. Live generation and external PR creation remain unverified |
| A5 | Discover needs, users, alternatives, dependencies, edge cases, metrics and acceptance criteria | Contracts verified | [A, D, E, G](../evaluation/PRODUCT_EVALUATION.md) cover discovery, CRM data, alternatives, readiness and resumption |
| A6 | Retain decisions, obtain approvals and create actionable tickets | Contracts verified | [B, C, F, H](../evaluation/PRODUCT_EVALUATION.md) exercised conflict decisions, stale review denial and persistent engineering tickets |
| A7 | Track status, blockers, stakeholder updates, follow-ups, validation and reopening | Local contracts verified | [A-H, K-L](../evaluation/OWNERSHIP_EVALUATION.md) cover PostgreSQL jobs, process recovery, blockers, validation and reopening |
| A8 | Learn from bugs, PRDs, policies, duplicates, feedback, errors and outdated knowledge | Reviewed lessons and retrieval verified | [I-J](../evaluation/OWNERSHIP_EVALUATION.md) cover private promotion, dispute and recurrence. Generalization remains open |
| A9 | Safe execution, bounded failures, explainability and no unauthorized production writes | Partial | [Five-model evaluation](../intelligence/MULTI_MODEL.md) exercised live screening, bounded dispatch and review. Local Docker limits verified. Broader calibration remains open |
| A10 | Interactive UI and flexible live changes across unseen inputs and model errors | Chrome and two local change exercises verified | Live held-out ResolveBench cases and interviewer-led changes remain open |
| S1 | Collection dashboard shows incorrect numbers | Reference repair verified | Three mismatches reproduced and corrected in Docker with five controls preserved |
| S2 | Need AI to improve agent productivity | Product handoff and follow-up tested | Two internal tickets, resolved dependency and rejection of premature measurement. Business benefit unverified |
| S3 | Calls blocked after 7 PM | Policy control verified | Scripted and adversarial reviewer tests passed. The live counterfactual stopped before obtaining a preview |
| S4 | Two stakeholders supply contradictory requirements | Attributed conflict and review tested | Assigned reviewer selected restricted scope in a synthetic test. Real decision outstanding |
| S5 | Generated fix fails automated tests | Scripted recovery verified | Docker rejected the partial fixture and accepted a fresh reference attempt. Live generation pending |
