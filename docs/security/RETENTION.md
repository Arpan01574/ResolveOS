# Retention and storage

[Documentation](../README.md) · [Security and operations](../README.md#security-and-operations)

Keep the organization, issues, messages, business events, decisions, PRD revisions, tickets, investigations, attempts, verification receipts, approvals, delivery evidence, responses, disputes and promoted knowledge indefinitely in this demonstration. Keep the audit history even if authorization later expires. Preserve jobs, attempts, notices, graph checkpoints and publication journals for reconciliation. The installed AsyncPostgresSaver exposes adelete_thread, adelete_for_runs and aprune. LangGraph thread deletion can remove resumable state and pending writes. No arbitrary checkpoint deletion or automatic job expiry runs here.

## Preview first

Use the [operator setup](../operations/OPERATIONS.md) to set the organization and active administrator UUIDs. The CLI trusts local host access, then rechecks the named administrator. Select only the correct dedicated artifact root and database. Stop other writers, verify a backup and review the dry run before applying.

~~~powershell
uv run --locked python -m resolveos.ops retention --org $org --actor $admin --days 30 --dry-run
uv run --locked python -m resolveos.ops retention --org $org --actor $admin --days 30 --apply
~~~

Preview is the default. Days must be 1 through 3650. Counts distinguish stopped sessions past the threshold from active, stale or recent sessions. Removal of eligible pulse rows requires an owner maintenance connection. The application lacks DELETE. Never place owner credentials in the API. Use a separate maintenance process. Preview can create a storage directory and its controller lock.

Scratch inventory is host-wide. Never share the same artifact root across installations. Maintenance considers only a canonical UUID folder containing a single old, regular, unlinked workspace.json with the exact discarded metadata shape, matching id, digests and null issue. It checks engineering attempts and verifications, memory references and observed action pointers across organizations. It skips unknown files, links and junctions. Active or issue-linked snapshots, every execution directory, receipts, backups and uncertain outcomes remain protected. Only the matching metadata file and empty folder can be unlinked. The byte estimate excludes row and filesystem overhead. File deletion cannot roll back with a database transaction. Retrying preview is safe. Keep untrusted users out of this root.

The operator discard and explicit purge paths reject issue-bound evidence. Recovery no longer trims older results automatically. At ten retained executions a workspace refuses new work. Source files remain limited to 65,536 bytes, patch JSON to 32,768 bytes and captured output to 256 KiB per stream. RESOLVEOS_STORAGE_MIB defaults to 1024 with a range of 4 through 65536. The admission scan reserves 3 MiB, limits enumeration to 50,000 entries and fails on unsafe paths. Concurrent processes can race this local preflight. Concurrent allocations, logs outside the root and backups require operator monitoring. The controller lock serializes Docker executions. Never use broad prune commands.

## Executed maintenance

On disposable test data, one old stopped pulse and one discarded scratch folder were eligible. One live pulse, an active issue workspace, another issue-bound workspace, a historical fixture receipt, an unrelated file and a pending job remained accessible after apply. The receipt in this retention test was synthetic. [Protected verification](../evaluation/RELIABILITY_EVALUATION.md) ran separately in real containers. Preview on the isolated application returned zero eligible records and one protected pulse. No user data was cleaned.
