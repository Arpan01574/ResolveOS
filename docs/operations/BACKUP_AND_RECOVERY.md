# PostgreSQL backup and recovery

Use the trusted workstation and the Compose **development** db service. Its owner is resolveos_owner. The API uses resolveos_app. This workflow requires PostgreSQL 17 with vector, both roles, Docker Compose, Git and the matching source revision. It uses the image's [pg_dump](https://www.postgresql.org/docs/17/app-pgdump.html) and [pg_restore](https://www.postgresql.org/docs/17/app-pgrestore.html). Never restore an untrusted archive. SQL in an archive executes with the restoring operator's authority.

## Take and verify a snapshot

Run in the repository root. Set the actual Compose project name. Stop new dispatch, let current work drain and keep workers offline. Avoid migrations during backup. Coordinate a separate snapshot of matching files. Use a private, access-controlled checkout on an encrypted volume.

~~~powershell
$project = 'resolveos'
$receipt = uv run --locked python -m resolveos.ops backup --project $project | ConvertFrom-Json
if ($LASTEXITCODE -ne 0) { throw 'Backup failed' }
$receipt
uv run --locked python -m resolveos.ops restore-check --project $project --id $receipt.id
~~~

Each new UUID under `.resolve_cache/backups` contains database.dump and manifest.json. The latter records source, time, format, PostgreSQL and extension versions, migration, checkout HEAD, bytes, SHA-256 and elapsed time. HEAD cannot identify dirty files. The operator directory is created exclusively with POSIX mode 0700 or an operator ACL on Windows. Check inherited OS rights and parent ownership. Archives contain private messages and source evidence. No application encryption, signed manifests, off-site storage, unattended expiry or PITR is provided. The digest detects accidental changes. A host administrator could replace both files. Keep these files out of Git, model prompts, build inputs and shared storage.

The full custom dump includes public and resolve_graph, data, indexes, trigger functions, permissions, notifications, approvals and durable jobs. Keep role provisioning separate. CollectCRM is a separate synthetic cluster. Rebuild it with the pinned image, migrations and seed from the [demo runbook](../guides/DEMO_RUNBOOK.md). A modified CRM dataset requires its own trusted database dump and role setup before relying on old diagnoses.

## Recovery order

1. Preserve the source and current ledger. Disable provider configuration, remote polling, publication and job claims. Capture the authoritative latest quota reservations, configuration, API signing material, source checkout, images, workspace folders, execution receipts and publication records independently. Handle secrets out of band. Pin or prepare the embedding files again.
2. Use restore-check. It validates the archive, creates a random template0 database with zero ordinary connections and restores in one transaction with exit on error. It compares schema versions and tests runtime privileges before restricting the application role to reads. Only then does it allow reader connections. No operator-provided destination or overwrite mode exists. The verification database is dropped on exit. After an interrupted check, inspect only its recorded database identity before any manual cleanup.
3. For real recovery, provision an isolated replacement cluster with identical role names and extensions. Restore the trusted dump with pg_restore --exit-on-error --single-transaction into a new empty database while the cluster is unreachable by applications. Keep the recovery environment offline. Compare row identities, approvals, checkpoint history, source and receipt digests. Verify migrations, runtime grants and authenticated reads. Keep the previous database intact for rollback.
4. Inspect every pending, retry, paused, dead-letter and running job, generation, interrupt, reserved action and publication. Check remote truth independently and record unknown outcomes. A missing response does not authorize a retry. Treat heartbeats as historical. Recheck active membership, role, issue cycle, review binding, delivery target, campaign authorization and remaining quota. Preserve newer ledger debits. If current accounting is uncertain keep inference disabled. Never replace current usage with an older ledger.
5. Have an operator explicitly authorize cutover and individual recoveries. Revalidate signing keys, application readiness and read paths before enabling selected tracking jobs. Keep irreversible work on hold until its outcome is known. This project has no automatic production failover.

## Local drill

`uv run --locked --group semantic python -m evaluation_fixtures.guard.recovery` is for an isolated, disposable **ros-guard** project on the standard local ports only. It inserts synthetic data. Never aim it at an existing installation. Start db, run migrate and generate independent local credentials first. It needs the development owner credential only during seeding. The restore itself runs in the db container.

Archive `fcc0972f-48b1-427e-ab1e-f6a87270112f` measured 270,463 bytes and 0.971 seconds for backup. Restore took 0.916 seconds on PostgreSQL 17.12 with vector 0.8.7 and migration 0007. A second CLI verification restored in 1.192 seconds. Times exclude seeding, inspection, operator work and cutover. All 48 table counts and sorted full-row fingerprints matched, including 17 checkpoints, 46 checkpoint writes, 3 issues, 4 messages, 4 issue events, 5 evidence rows, one revision, one review, one approval, two tickets, one engineering investigation, 12 lifecycle events, 10 notices, one delivery and validation, one pulse and seven jobs. Six unfinished jobs remained frozen. One application startup, readiness, authentication and eight scoped reads succeeded. The restricted role passed pre-quarantine checks. The application never acquired write access to the restored copy. This is one workstation drill with synthetic records.
