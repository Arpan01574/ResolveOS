# Workflow requirements

[Documentation](../README.md) · [Project overview](../../README.md)

Each issue has an owner, a visible history and a decision that can be challenged when the evidence changes. The following scenarios define the behavior exercised in the [controlled demonstrations](../../README.md#five-scenarios).

| User need | Expected behavior | Evidence to inspect |
|---|---|---|
| Explain a dashboard discrepancy | Clarify the period and metric, compare like-for-like totals, then check the governing rule. | [Investigation](../engineering/AGENT_EXECUTION.md) and the [CRM data contract](../engineering/CRM.md) |
| Reduce time spent on reporting | Measure repetitive work, compare existing features with alternatives and agree on a success criterion. | [PRD revisions, sources and approval](PRD_WORKFLOW.md) |
| Distinguish policy from a defect | Check the current rule against what the system actually did. Reconsider the classification if observed behavior changes. | [Decision checks](../evaluation/AGENT_EVALUATION.md) |
| Resolve competing access requests | Keep each stakeholder’s position attributable. Require an authorized resolution before releasing dependent work. | [Governance](PRODUCT_GOVERNANCE.md) and [review workflow](PRD_WORKFLOW.md) |
| Recover from a failed repair | Preserve the first failure, revise the hypothesis and test a distinct candidate in isolation. | [Repair workflow](../engineering/REPAIR_WORKFLOW.md) and [sandbox controls](../security/SANDBOX.md) |

## Acceptance and ownership

A passing candidate still needs independent review and an authorized human decision. Publication needs a separately approved destination. For product changes, approval binds to a specific revision and only covers work in its scope.

The owner records delivery against the agreed target. The requester can confirm the outcome, ask for more information or dispute it. The [issue lifecycle](ISSUE_LIFECYCLE.md) sets the conditions for closure and reopening.

See [recorded outcomes](../FINAL_EVALUATION.md) for the distinction between scripted demonstrations and live decisions.
