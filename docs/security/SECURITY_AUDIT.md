# Access control verification

[Documentation](../README.md) · [Security controls](SECURITY.md) · [Threat model](THREAT_MODEL.md)

Use this matrix to review a change to an endpoint, role or worker. The server must check the actor’s current authority again when it applies a change. Hiding a button is insufficient.

| Area | Required checks | Test evidence |
|---|---|---|
| Authentication and membership | Verify signed claims, expiry, active account and current organization membership. | [Authentication and API tests](../../tests) |
| Issue, conversation and history | Enforce report visibility and separate access to technical events. Derive actor and sequence on the server. | [Organization and access checks](../../tests/guard/test_operations.py) |
| Agent decisions | Bind actor, run, issue, capability, budget and current interrupt. Reject stale responses. | [Registered capabilities](../capabilities.json) · [Authority tests](../../tests/guard/test_authority.py) |
| Repair and verification | Check enrollment, exact attempt, workspace, protected result and approval digest. Keep the Docker socket and evaluator outside candidate access. | [Protected workflows](../evaluation/ENGINEERING_EVALUATION.md) · [Isolation probes](../evaluation/DOCKER_VERIFICATION.md#runtime-isolation) |
| Product decisions | Verify the current reviewer, scope, disclosure, document revision and validated plan. | [Product tests](../../tests/product) |
| Ownership and notifications | Recheck the current issue cycle, responsible actor, recipient visibility, requester response and closure permission. | [Ownership tests](../../tests/flow) |
| Operations and recovery | Restrict diagnostics and recovery commands to authorized staff. Keep unfinished work frozen during restore. | [Reliability checks](../evaluation/RELIABILITY_EVALUATION.md) · [Recovery drill](../operations/BACKUP_AND_RECOVERY.md) |

## Trust boundaries

* Application permissions and PostgreSQL grants are complementary. Use a restricted runtime role and keep migrations separate.
* Treat retrieved text, documents and model responses as untrusted input. The [model profile](../intelligence/MULTI_MODEL.md) screens approved synthetic material with a validated local classifier or the selected hosted service.
* Require separate [publication authority](../operations/GITHUB_INTEGRATION.md) for a specific destination. A local review or successful test cannot grant it.

These checks cover the tested local deployment. They do not certify independent tenant isolation, production hardening or every possible model response.
