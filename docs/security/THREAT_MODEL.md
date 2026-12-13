# ResolveGuard threat model

[Documentation](../README.md) · [Security and operations](../README.md#security-and-operations)

This model covers a local installation with synthetic data. Host administrators, migrations, installed dependencies, Docker daemon and evaluator maintainers are trusted. Model output, content retrieved from any source, inbound identifiers, candidates and remote responses carry no authority. A database or host administrator can bypass application controls.

| Boundary and assets | Failure or abuse | Existing protection | Hardening and check |
|---|---|---|---|
| HTTP to FastAPI, identities, JWTs, private issues and messages | impersonation, enumeration, resource exhaustion | Argon2, signed expiring tokens, active memberships, scoped issue access | bound streams and login work, check token lifetime, test cross-scope reads |
| API to PostgreSQL and LangGraph, requirements and evidence | foreign references, replay, forged decisions | scoped foreign keys, read filters, restricted role, checkpoints | verify SQL grants, recheck state transitions, retain approval history |
| Provider and proposed tool to executor, source, credentials and quota ledger | injected instructions, leaks, oversized calls, paid fallback | typed registry, delegation, projection, durable local reservations | freeze capability inventory and measure final envelopes offline |
| Queue to worker, job ownership | duplicate effects after interruption or revocation | generation fencing, retry ceiling, unknown outcome holds | measure heartbeats, expire leases, recheck authority and admission |
| Trusted host to candidate to protected verifier and CollectCRM | traversal, tampering, resource abuse, manipulated measurements | disposable workspaces, restricted container, synthetic DB and independent evaluation | validate artifact identity and limits, rerun protected fixtures |
| Human to authoritative state and GitHub adapter | stale review or PRD, false closure, token disclosure, unintended publication | versioned decisions, candidate digest, explicit publication, read-only polling | exercise mismatch, permission and delivery checks offline |
| Resolution to archive | poisoned shared guidance | scoped sources, separate promotion and provenance | test retrieval and untrusted text boundaries |
| Operator to backup, storage and restore | loss, disclosure, replay of pending external work | database transactions and immutable history | restrict cleanup, verify isolated restore and quarantine writes |

The [OWASP REST guidance](https://cheatsheetseries.owasp.org/cheatsheets/REST_Security_Cheat_Sheet.html) informs the checks on request limits, token claims and endpoint authorization. Local loopback HTTP still requires a trusted workstation. Network deployment requires TLS, hardened ingress and independent secret management. Shared-kernel containers, application-managed tenancy, trusted archives, mutable local disks and a single-host quota ledger remain trust assumptions. See the [access control matrix](SECURITY_AUDIT.md) and [reliability tests](../evaluation/RELIABILITY_EVALUATION.md).
